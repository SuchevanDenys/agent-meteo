"""Logica de acces la Open-Meteo (geocodare, prognoză, istoric) + cache."""
import json
import os
import random
import time
import unicodedata
from datetime import date
from pathlib import Path

import httpx

from cache import TTLCache
from stats import summarize_series

ROOT = Path(__file__).resolve().parent.parent

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
SOURCE = "Open-Meteo (open-meteo.com)"



def _env_seconds(name, default):
    try:
        return max(0, int(os.getenv(name, default)))
    except ValueError:
        return default


TTL_GEO = _env_seconds("CACHE_TTL_GEOCODE", 30 * 24 * 3600)      # coordonatele nu se schimbă
TTL_FORECAST = _env_seconds("CACHE_TTL_FORECAST", 3600)          # prognoza se actualizează orar
TTL_HISTORY = _env_seconds("CACHE_TTL_HISTORY", 7 * 24 * 3600)   # arhiva se completează cu întârziere

MAX_FORECAST_DAYS = 16
ARCHIVE_START = date(1940, 1, 1)
MAX_HISTORY_DAYS = 366
DAILY_ROWS_LIMIT = 62  # peste acest interval se returnează doar sumarul

_cache = None


def get_cache():
    global _cache
    if _cache is None:
        path = Path(os.getenv("CACHE_PATH", ".cache/weather.sqlite"))
        if not path.is_absolute():
            path = ROOT / path
        _cache = TTLCache(path)
    return _cache


class ApiError(Exception):
    pass


def _http_get(url, params, attempts=3, base_delay=1.0, max_delay=8.0):
    """GET cu retry la erori temporare (429, 5xx, rețea): backoff exponențial cu jitter, fără pauză după ultima încercare."""
    last = None
    for attempt in range(1, attempts + 1):
        try:
            r = httpx.get(url, params=params, timeout=15)
            if r.status_code == 429 or r.status_code >= 500:
                raise httpx.HTTPStatusError(f"HTTP {r.status_code}", request=r.request, response=r)
            if r.status_code >= 400:
                try:
                    reason = r.json().get("reason", r.text)
                except Exception:  # noqa: BLE001
                    reason = r.text
                raise ApiError(f"API a respins cererea ({r.status_code}): {reason}")
            return r.json()
        except (httpx.TransportError, httpx.HTTPStatusError) as e:
            last = e
            if attempt < attempts:
                d = min(max_delay, base_delay * 2 ** (attempt - 1))
                time.sleep(d / 2 + random.uniform(0, d / 2))
    raise ApiError(f"API indisponibil după {attempts} încercări: {last}")


def _cached_get(prefix, url, params, ttl):
    key = prefix + ":" + json.dumps(params, sort_keys=True)
    hit = get_cache().get(key)
    if hit is not None:
        return hit, True
    data = _http_get(url, params)
    get_cache().set(key, data, ttl)
    return data, False


def _norm(text):
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).lower().strip()


def _err(error_type, message):
    return {"ok": False, "error_type": error_type, "error": message}


_ZILE_RO = ["luni", "marți", "miercuri", "joi", "vineri", "sâmbătă", "duminică"]


def _weekday_ro(day_iso):
    """Ziua săptămânii (română) pentru o dată ISO, calculată în cod."""
    return _ZILE_RO[date.fromisoformat(day_iso).weekday()]


WMO = {
    0: "senin", 1: "predominant senin", 2: "parțial noros", 3: "noros",
    45: "ceață", 48: "ceață cu chiciură",
    51: "burniță ușoară", 53: "burniță", 55: "burniță densă",
    56: "burniță înghețată", 57: "burniță înghețată densă",
    61: "ploaie slabă", 63: "ploaie moderată", 65: "ploaie puternică",
    66: "ploaie înghețată", 67: "ploaie înghețată puternică",
    71: "ninsoare slabă", 73: "ninsoare moderată", 75: "ninsoare puternică",
    77: "fulgi de zăpadă", 80: "averse slabe", 81: "averse moderate",
    82: "averse violente", 85: "averse de zăpadă", 86: "averse puternice de zăpadă",
    95: "furtună", 96: "furtună cu grindină ușoară", 99: "furtună cu grindină puternică",
}


# ---------------------------------------------------------------- geocode
DEFAULT_COUNTRY = os.getenv("DEFAULT_COUNTRY", "RO").strip().upper()
BIG_CITY_POPULATION = 500_000  # orașele mari nu mai cer confirmare când sunt în afara țării implicite


def _search_places(oras, country=None):
    """Caută locuri în Open-Meteo Geocoding. Returnează (candidați, din_cache)."""
    params = {"name": oras, "count": 10, "language": "ro", "format": "json"}
    if country:
        params["countryCode"] = country
    data, cached = _cached_get("geo", GEOCODE_URL, params, TTL_GEO)
    cands = [
        {
            "name": r.get("name"),
            "admin1": r.get("admin1"),
            "country": r.get("country"),
            "country_code": r.get("country_code"),
            "latitude": r.get("latitude"),
            "longitude": r.get("longitude"),
            "population": r.get("population") or 0,
            "timezone": r.get("timezone"),
        }
        for r in (data.get("results") or [])
    ]
    return cands, cached


# Coordonatele returnate de geocode în procesul curent: singurele acceptate de get_forecast / get_history.
COORD_TOLERANCE = 0.01  # ~1 km: modelul poate rotunji coordonatele la 2 zecimale
_geocoded = set()


def _remember(places):
    _geocoded.update((p["latitude"], p["longitude"]) for p in places)


def _check_geocoded(lat, lon):
    if any(abs(lat - a) <= COORD_TOLERANCE and abs(lon - b) <= COORD_TOLERANCE for a, b in _geocoded):
        return None
    return _err("not_geocoded", f"Coordonatele ({lat}, {lon}) nu provin din geocode. Apelează întâi geocode pentru acest loc, "
                                "apoi folosește exact latitude și longitude din rezultat.")


def _pick(cands, oras):
    """Alege locul potrivit dintre candidați. Returnează (loc, None) sau (None, variante_ambigue)."""
    exact = [c for c in cands if _norm(c["name"] or "") == _norm(oras)] or cands[:1]
    if len(exact) > 1:
        exact.sort(key=lambda c: c["population"], reverse=True)
        top, second = exact[0]["population"], exact[1]["population"]
        if not (top > 0 and top >= 5 * second):  # niciun loc nu domină clar -> ambiguu
            return None, exact[:5]
    return exact[0], None


def geocode(oras, tara=None):
    """Coordonatele unui oraș. Statusuri: unique | ambiguous | confirm | eroare not_found.

    - Dacă `tara` lipsește, se caută întâi în țara implicită (DEFAULT_COUNTRY, de obicei RO).
    - Dacă locul există doar în altă țară și e mic, se cere confirmarea utilizatorului (status 'confirm'),
      ca „Sucheveny" să nu ajungă în Ucraina fără avertisment.
    """
    oras = (oras or "").strip()
    if not oras:
        return _err("invalid_input", "Numele orașului este gol.")
    explicit = (tara or "").strip().upper() or None
    try:
        in_default = False
        if explicit:
            cands, cached = _search_places(oras, explicit)
        else:
            cands, cached = ([], True)
            if DEFAULT_COUNTRY:
                cands, cached = _search_places(oras, DEFAULT_COUNTRY)
                in_default = bool(cands)
            if not cands:
                cands, cached = _search_places(oras)
    except ApiError as e:
        return _err("api_error", str(e))

    if not cands:
        return _err("not_found", f"Nu am găsit niciun loc cu numele '{oras}'.")

    chosen, ambiguous = _pick(cands, oras)
    if ambiguous:
        _remember(ambiguous)  # după precizare („Springfield, Illinois”), agentul folosește unul dintre candidați
        return {
            "ok": True,
            "status": "ambiguous",
            "message": ("Există mai multe locații cu acest nume. Cere utilizatorului să precizeze țara sau regiunea. "
                        "Dacă a precizat-o deja, nu mai întreba: folosește coordonatele candidatului potrivit."),
            "candidates": ambiguous,
            "source": SOURCE,
        }

    _remember([chosen])
    outside_default = bool(DEFAULT_COUNTRY) and not explicit and not in_default
    if outside_default and chosen["population"] < BIG_CITY_POPULATION:
        return {
            "ok": True,
            "status": "confirm",
            "message": (
                f"'{oras}' nu există în țara implicită ({DEFAULT_COUNTRY}). Cel mai apropiat rezultat este "
                f"{chosen['name']} ({chosen.get('admin1')}, {chosen.get('country')}). "
                "Întreabă utilizatorul dacă a vrut acel loc; dacă da, apelează din nou geocode cu `tara` setat."
            ),
            "candidates": [chosen],
            "source": SOURCE,
        }
    return {"ok": True, "status": "unique", "location": chosen, "source": SOURCE, "cached": cached}


# ---------------------------------------------------------------- summary
def _summaries(rows, fields):
    out = {}
    for f in fields:
        s = summarize_series([r.get(f) for r in rows])
        if s["ok"]:
            out[f] = {k: s[k] for k in ("count", "min", "max", "mean", "total")}
    return out


def _check_coords(lat, lon):
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return _err("invalid_input", "Coordonatele trebuie să fie numere.")
    if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        return _err("invalid_input", "Coordonate invalide (lat în [-90,90], lon în [-180,180]).")
    return None


# ---------------------------------------------------------------- forecast
def get_forecast(lat, lon, zile):
    bad = _check_coords(lat, lon)
    if bad:
        return bad
    lat, lon = float(lat), float(lon)
    try:
        zile_int = int(zile)
        if zile_int != float(zile):
            raise ValueError
    except (TypeError, ValueError):
        return _err("invalid_input", "'zile' trebuie să fie un număr întreg între 1 și 16.")
    zile = zile_int
    if zile < 1 or zile > MAX_FORECAST_DAYS:
        return _err("invalid_input", f"'zile' trebuie să fie între 1 și {MAX_FORECAST_DAYS}. Prognoza nu poate depăși {MAX_FORECAST_DAYS} zile.")
    bad = _check_geocoded(lat, lon)
    if bad:
        return bad
    params = {
        "latitude": round(lat, 4),
        "longitude": round(lon, 4),
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,wind_speed_10m_max",
        "forecast_days": zile,
        "timezone": "auto",
    }
    try:
        data, cached = _cached_get("fc", FORECAST_URL, params, TTL_FORECAST)
    except ApiError as e:
        return _err("api_error", str(e))
    d = data.get("daily", {})
    rows = []
    for i, day in enumerate(d.get("time", [])):
        code = (d.get("weather_code") or [None] * (i + 1))[i]
        rows.append({
            "date": day,
            "weekday": _weekday_ro(day),
            "conditions": WMO.get(code, f"cod {code}") if code is not None else "necunoscut",
            "temp_max_c": d["temperature_2m_max"][i],
            "temp_min_c": d["temperature_2m_min"][i],
            "precipitation_mm": d["precipitation_sum"][i],
            "precip_probability_pct": d["precipitation_probability_max"][i],
            "wind_max_kmh": d["wind_speed_10m_max"][i],
        })
    return {
        "ok": True,
        "type": "forecast",
        "location": {"latitude": data.get("latitude"), "longitude": data.get("longitude"), "timezone": data.get("timezone")},
        "period": {"start": rows[0]["date"], "end": rows[-1]["date"]} if rows else None,
        "daily": rows,
        "summary": _summaries(rows, ["temp_max_c", "temp_min_c", "precipitation_mm", "precip_probability_pct", "wind_max_kmh"]),
        "source": SOURCE,
        "cached": cached,
    }


# ---------------------------------------------------------------- history
def get_history(lat, lon, data_start, data_end):
    bad = _check_coords(lat, lon)
    if bad:
        return bad
    lat, lon = float(lat), float(lon)
    try:
        start = date.fromisoformat(data_start)
        end = date.fromisoformat(data_end)
    except (TypeError, ValueError):
        return _err("invalid_input", "Datele trebuie să fie în format YYYY-MM-DD.")
    today = date.today()
    if start > end:
        return _err("invalid_input", "data_start este după data_end.")
    if start < ARCHIVE_START:
        return _err("no_data", f"Nu există date istorice înainte de {ARCHIVE_START.isoformat()}.")
    if start > today:
        return _err("no_data", "Intervalul este în viitor: nu există date istorice. Pentru viitor folosește get_forecast (max 16 zile).")
    if end > today:
        end = today
    if (end - start).days + 1 > MAX_HISTORY_DAYS:
        return _err("invalid_input", f"Interval prea lung (max {MAX_HISTORY_DAYS} zile per apel).")

    bad = _check_geocoded(lat, lon)
    if bad:
        return bad
    params = {
        "latitude": round(lat, 4),
        "longitude": round(lon, 4),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "daily": "temperature_2m_max,temperature_2m_min,temperature_2m_mean,precipitation_sum",
        "timezone": "auto",
    }
    try:
        data, cached = _cached_get("hist", ARCHIVE_URL, params, TTL_HISTORY)
    except ApiError as e:
        return _err("api_error", str(e))
    d = data.get("daily", {})
    rows = []
    for i, day in enumerate(d.get("time", [])):
        rows.append({
            "date": day,
            "weekday": _weekday_ro(day),
            "temp_max_c": d["temperature_2m_max"][i],
            "temp_min_c": d["temperature_2m_min"][i],
            "temp_mean_c": d["temperature_2m_mean"][i],
            "precipitation_mm": d["precipitation_sum"][i],
        })
    summary = _summaries(rows, ["temp_max_c", "temp_min_c", "temp_mean_c", "precipitation_mm"])
    precip = [r["precipitation_mm"] for r in rows if r["precipitation_mm"] is not None]
    summary["rainy_days_ge_1mm"] = sum(1 for p in precip if p >= 1.0)
    result = {
        "ok": True,
        "type": "history",
        "location": {"latitude": data.get("latitude"), "longitude": data.get("longitude"), "timezone": data.get("timezone")},
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "summary": summary,
        "source": SOURCE,
        "cached": cached,
    }
    notes = []
    if len(rows) <= DAILY_ROWS_LIMIT:
        result["daily"] = rows
    else:
        notes.append(f"Interval > {DAILY_ROWS_LIMIT} zile: se returnează doar sumarul (calculat în cod).")
    if end != date.fromisoformat(data_end):
        notes.append("data_end a fost limitată la azi.")
    missing = sum(1 for r in rows if r["temp_max_c"] is None)
    if missing:
        notes.append(f"{missing} zile fără date (arhiva are o întârziere de câteva zile); ignorate în summary.")
    if notes:
        result["note"] = " ".join(notes)
    return result
