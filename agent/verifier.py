"""Agent verificator: extrage valorile numerice din răspuns și le compară (în cod) cu rezultatele instrumentelor."""
import json
import re
import unicodedata
from datetime import date

EXTRACT_PROMPT = """Ești un extractor de afirmații numerice. Primești un răspuns despre vreme.
Extrage DOAR valorile numerice despre vreme/climă: temperaturi, precipitații (mm), probabilități (%),
viteze de vânt, număr de zile ploioase, diferențe sau procente între valori.
NU extrage: date calendaristice, ani, coordonate, numărul de zile cerut, numărul de orașe, ore.
În `text` păstrează cuvintele care arată o comparație (ex. „cu 3 mm mai mult decât”).
Dacă apare un interval ("între 10 și 15 °C") extrage două valori separate.
Răspunde STRICT cu JSON, fără alt text:
{"claims":[{"text":"fragment scurt din răspuns","value":"12.5","unit":"°C"}]}
`value` e scris exact ca în text, ca șir de caractere. Dacă nu există valori: {"claims":[]}"""


# Numere care NU sunt date meteo: nu pot confirma o afirmație (altfel „47” ar fi „confirmat” de latitudine).
NON_WEATHER_KEYS = {"latitude", "longitude", "lat", "lon", "population", "count", "ignored", "candidates"}


def collect_numbers(obj, out, skip=NON_WEATHER_KEYS):
    """Adună recursiv numerele meteo din rezultatele instrumentelor (ignoră coordonate, populație, contoare)."""
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        if obj == obj:  # ignoră NaN
            out.append(float(obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k not in skip:
                collect_numbers(v, out, skip)
    elif isinstance(obj, list):
        for v in obj:
            collect_numbers(v, out, skip)


def _decimals(value_str):
    return len(value_str.split(".")[1]) if "." in value_str else 0


# O valoare „derivată” e acceptată doar dacă fragmentul exprimă o comparație sau un calcul.
COMPARE = re.compile(r"diferen|mai (mult|putin|cald|rece|ploios|uscat|mic|mare)|fata de|decat|in plus|in minus|total|peste medi|sub medi")


def derivation_pool(evidence):
    """Numerele din care se pot calcula valori derivate: doar statisticile (nu fiecare rând zilnic)."""
    out = []
    for ev in evidence:
        if isinstance(ev, dict):
            collect_numbers(ev.get("summary", {}), out)
            collect_numbers([ev.get(k) for k in ("min", "max", "mean", "total") if k in ev], out)
    return sorted(set(round(p, 3) for p in out))


# Modelul lasă uneori unitatea lipită de valoare („0%”, „12.4 °C”).
_UNIT_SUFFIX = re.compile(r"(?<=\d)\s*(%|°\s*C|mm|km/h)$")


def check_claim(value_str, pool, derive_from=()):
    """Returnează 'direct', 'derivat' sau None (neconfirmat)."""
    value_str = _UNIT_SUFFIX.sub("", value_str.strip())
    try:
        v = float(value_str.replace(",", ".").replace("−", "-").strip())
    except ValueError:
        return None
    vs = value_str.replace(",", ".").strip()
    tol = 0.5 * 10 ** (-_decimals(vs)) + 1e-9

    for p in pool:
        if abs(p - v) <= tol:
            return "direct"

    if derive_from:  # valori derivate: diferențe, sume, procente
        tol_d = tol + 0.05
        av = abs(v)
        for i, a in enumerate(derive_from):
            for b in derive_from[i + 1:]:
                if abs(abs(a - b) - av) <= tol_d or abs(a + b - v) <= tol_d:
                    return "derivat"
                for x, y in ((a, b), (b, a)):
                    if y != 0 and abs(abs((x - y) / y * 100) - av) <= tol_d:
                        return "derivat"
    return None


def _parse_claims(text):
    text = (text or "").strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        claims = json.loads(m.group(0)).get("claims", [])
    except (json.JSONDecodeError, AttributeError):
        return None
    return [c for c in claims if isinstance(c, dict)] if isinstance(claims, list) else None


def verify_answer(llm, answer, evidence):
    """Rulează verificarea. Returnează dict cu rezumat + text de adăugat la răspuns."""
    msg = llm.chat([
        {"role": "system", "content": EXTRACT_PROMPT},
        {"role": "user", "content": answer},
    ])
    claims = _parse_claims(msg.content)
    if claims is None:
        return {"available": False, "text": "\n\nVerificare numerică: indisponibilă (extragerea valorilor a eșuat)."}

    pool = []
    for ev in evidence:
        collect_numbers(ev, pool)
    pool = sorted(set(round(p, 3) for p in pool))

    stats = derivation_pool(evidence)
    results = []
    for c in claims:
        value = str(c.get("value", "")).strip()
        compare = COMPARE.search(_fara_diacritice(str(c.get("text", ""))))
        status = check_claim(value, pool, stats if compare else ()) if value else None
        results.append({"text": c.get("text", ""), "value": value, "unit": c.get("unit", ""), "status": status})

    total = len(results)
    confirmed = [r for r in results if r["status"]]
    unconfirmed = [r for r in results if not r["status"]]

    if total == 0:
        text = "\n\nVerificare numerică: răspunsul nu conține valori numerice de verificat."
    else:
        text = f"\n\nVerificare numerică: {len(confirmed)}/{total} valori confirmate de datele instrumentelor."
        derived = [r for r in confirmed if r["status"] == "derivat"]
        if derived:
            text += " (" + ", ".join(f"{r['value']} {r['unit']}".strip() for r in derived) + " – valori derivate din date, confirmate prin calcul)"
        if unconfirmed:
            lst = "; ".join(f"{r['value']} {r['unit']} ({r['text']})".strip() for r in unconfirmed)
            text += f"\nATENȚIE – nu am putut confirma: {lst}."
    return {
        "available": True,
        "total": total,
        "confirmed": len(confirmed),
        "unconfirmed": unconfirmed,
        "claims": results,
        "text": text,
    }


# ---------------------------------------------------------------- verificarea zilelor săptămânii
_ZILE_FARA = ["luni", "marti", "miercuri", "joi", "vineri", "sambata", "duminica"]
_ZILE_AFIS = ["luni", "marți", "miercuri", "joi", "vineri", "sâmbătă", "duminică"]
_LUNI = ["ianuarie", "februarie", "martie", "aprilie", "mai", "iunie", "iulie",
         "august", "septembrie", "octombrie", "noiembrie", "decembrie"]
_PAT = re.compile(
    r"\b(luni|marti|miercuri|joi|vineri|sambata|duminica)\b[\s,(]*(\d{1,2})\s+(" + "|".join(_LUNI) + r")(?:\s+(\d{4}))?"
)


def _fara_diacritice(text):
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def _nearest_year(month, day, today):
    """Anul cel mai apropiat de azi pentru o dată scrisă fără an (în decembrie, „2 ianuarie” e anul viitor)."""
    best = None
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            d = date(year, month, day)
        except ValueError:
            continue
        if best is None or abs((d - today).days) < abs((best - today).days):
            best = d
    return best


def check_weekdays(answer, today=None):
    """Verifică în cod dacă perechile 'zi, dată' din răspuns sunt corecte. Returnează text de adăugat sau ''."""
    today = today or date.today()
    bad = []
    for m in _PAT.finditer(_fara_diacritice(answer)):
        zi, nr, luna, an = m.groups()
        try:
            dt = date(int(an), _LUNI.index(luna) + 1, int(nr)) if an else _nearest_year(_LUNI.index(luna) + 1, int(nr), today)
        except ValueError:
            continue
        if dt is None:
            continue
        real = dt.weekday()
        if _ZILE_FARA[real] != zi:
            bad.append(f"„{m.group(0).strip()}” – {dt.isoformat()} este de fapt {_ZILE_AFIS[real]}")
    if not bad:
        return ""
    return "\n\nATENȚIE – zile ale săptămânii greșite în răspuns: " + "; ".join(bad) + "."
