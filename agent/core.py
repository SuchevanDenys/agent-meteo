"""Agentul: buclă LLM <-> instrumente MCP.

Fluxul unei întrebări:
  1. trimitem modelului întrebarea + lista de instrumente MCP;
  2. dacă modelul cere instrumente, le executăm (erorile se întorc ca date, nu opresc agentul);
  3. repetăm până când modelul dă răspunsul final sau se atinge MAX_STEPS (= apeluri către model);
  4. un al doilea pas (verificator) confirmă în cod valorile numerice și zilele săptămânii.
La o eroare definitivă a furnizorului (după retry-urile din llm_client), întrebarea se reia pe furnizorul de rezervă.
"""
import asyncio
import json
import os
import sys
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from dotenv import load_dotenv
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

from .llm_client import env_int, select_providers  # noqa: E402
from .verifier import check_weekdays, verify_answer  # noqa: E402

ZILE = ["luni", "marți", "miercuri", "joi", "vineri", "sâmbătă", "duminică"]
LUNI = ["ianuarie", "februarie", "martie", "aprilie", "mai", "iunie", "iulie",
        "august", "septembrie", "octombrie", "noiembrie", "decembrie"]

SYSTEM_PROMPT = """Ești un asistent meteo care răspunde în română. Azi este {today}. Locurile se caută implicit în țara cu codul {country}.

REGULI:
1. Pentru orice dată meteo (prognoză sau istoric) FOLOSEȘTE instrumentele. Nu inventa valori și nu te baza pe memorie.
2. Apelează întâi `geocode` pentru fiecare loc. Statusuri:
   - "unique": continuă;
   - "ambiguous": NU alege singur; listează variantele (nume, regiune, țară) și cere utilizatorului să precizeze;
     dacă utilizatorul a precizat deja regiunea, nu mai întreba: folosește coordonatele candidatului din acea regiune;
   - "confirm": locul există doar în altă țară; întreabă utilizatorul dacă a vrut acel loc și NU continua până nu confirmă
     (după confirmare apelează geocode cu `tara` = codul țării, ex. UA);
   - eroare "not_found": spune clar că locul nu a fost găsit și nu apela alte instrumente pentru el.
   Dacă utilizatorul precizează țara sau statul, trimite `tara` (cod ISO din 2 litere, ex. US).
3. `get_forecast` începe de AZI și acoperă maximum 16 zile. `get_history` acoperă de la 1940-01-01 până în urmă cu câteva zile; pentru viitor nu există date istorice.
   Orice dată dinaintea zilei de azi ({today_iso}) este în TRECUT: folosește get_history (ex. o lună încheiată din anul curent).
4. Nu calcula statistici în minte. Folosește câmpul `summary` din rezultate sau instrumentul `summarize_series`.
5. Pentru „mai ploios/cald decât media" compară perioada cerută cu aceeași perioadă din minimum 3 ani anteriori (apeluri get_history separate).
6. FORMA RĂSPUNSULUI: tabelul zilnic cu valorile este afișat automat utilizatorului de aplicație. NU repeta valorile zi cu zi.
   Scrie doar o concluzie scurtă (maximum 8 rânduri), argumentată cu valorile esențiale, apoi o linie „Sursa: Open-Meteo; interval: ...".
7. Dacă datele disponibile nu permit răspunsul (întrebare în afara domeniului meteo, date în viitor, înainte de 1940, loc inexistent), răspunde începând cu exact „Nu pot răspunde cu aceste date" și explică pe scurt de ce.
8. Dacă un instrument returnează o eroare, citește mesajul, corectează argumentele și încearcă o singură dată sau explică problema utilizatorului.
9. Menționează mereu locul folosit (nume, regiune, țară).
10. Datele sunt zilnice, nu orare: dacă utilizatorul cere ore (seara, dimineața), spune că ai doar valori pe zi întreagă.
11. Numele zilei săptămânii îl iei din câmpul `weekday` al rezultatelor sau din calendar; NU îl deduci singur.
"""


def calendar_extra(d0):
    """Calendarul următoarelor 16 zile, cu valoarea `zile` necesară pentru get_forecast.
    Îl calculăm în cod, pentru că modelele mici greșesc ușor zilele săptămânii și intervalele."""
    items = []
    for i in range(16):
        d = d0 + timedelta(days=i)
        tag = " (azi)" if i == 0 else (" (mâine)" if i == 1 else "")
        items.append(f"{ZILE[d.weekday()]} {d.isoformat()}{tag} -> zile={i + 1}")
    return (
        "\nCALENDAR (valoarea `zile` pentru get_forecast ca prognoza să includă ziua respectivă ca ultimă zi):\n"
        + "; ".join(items)
        + "\nPentru un interval (ex. „sâmbătă până marți”) cere `zile` cel puțin cât arată calendarul pentru ULTIMA zi cerută.\n"
    )


def system_prompt():
    d = date.today()
    today = f"{ZILE[d.weekday()]}, {d.day} {LUNI[d.month - 1]} {d.year} ({d.isoformat()})"
    country = os.getenv("DEFAULT_COUNTRY", "RO")
    return (SYSTEM_PROMPT.replace("{today_iso}", d.isoformat()).replace("{today}", today)
            .replace("{country}", country) + calendar_extra(d))


def _clean_schema(node):
    """Curăță schema JSON a instrumentelor pentru compatibilitate cu furnizorii (anyOf/null, title, default)."""
    if isinstance(node, dict):
        node = {k: v for k, v in node.items() if k not in ("title", "default")}
        if "anyOf" in node:
            options = [o for o in node["anyOf"] if o.get("type") != "null"]
            if len(options) == 1:
                merged = {k: v for k, v in node.items() if k != "anyOf"}
                merged.update(options[0])
                node = merged
        return {k: _clean_schema(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_clean_schema(x) for x in node]
    return node


def to_openai_tools(mcp_tools):
    """Convertește instrumentele MCP în formatul de „function calling" OpenAI."""
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description or "",
                "parameters": _clean_schema(t.inputSchema),
            },
        }
        for t in mcp_tools
    ]


TOOL_RESULT_MAX_CHARS = 6000  # peste această lungime, rândurile zilnice nu mai sunt trimise modelului


def for_model(result: dict, max_chars: int) -> str:
    """Textul rezultatului unui instrument, așa cum îl primește modelul.

    Modelele locale au context mic (Ollama pornește implicit cu 4096 de tokeni): dacă rezultatul e prea lung,
    renunțăm la rândurile zilnice și păstrăm `summary` (calculat în cod). Utilizatorul vede oricum tabelul complet,
    pentru că interfața îl construiește din rezultatul original, nu din ce primește modelul.
    """
    daily = result.get("daily") if isinstance(result, dict) else None
    if isinstance(daily, list) and daily and all(isinstance(r, dict) for r in daily):
        # format tabelar: numele coloanelor o singură dată (~50% mai puțini tokeni decât o listă de obiecte)
        cols = list(daily[0])
        result = {**result, "daily": {"columns": cols, "rows": [[r.get(c) for c in cols] for r in daily]}}
    text = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    if max_chars and len(text) > max_chars and isinstance(result, dict) and "daily" in result:
        slim = {k: v for k, v in result.items() if k != "daily"}
        slim["note"] = (f"{len(daily)} rânduri zilnice omise pentru a încăpea în context; "
                        "folosește `summary` (calculat în cod).")
        text = json.dumps(slim, ensure_ascii=False, separators=(",", ":"))
    return text


def assistant_message(msg, step: int) -> dict:
    """Mesajul asistentului (cu cererile de instrumente) pentru istoric.

    Se păstrează câmpurile primite de la furnizor pentru fiecare apel; în special `extra_content`, unde Gemini 3
    pune `thought_signature`: fără el, următorul apel e respins cu 400. Câmpurile necunoscute de pe mesaj
    (ex. `reasoning` de la Ollama) NU se trimit înapoi, pentru că furnizorii stricți (Mistral) le resping.
    """
    calls = []
    for i, tc in enumerate(msg.tool_calls or []):
        dumped = tc.model_dump(exclude_none=True)
        call = {
            "id": tc.id or f"call{step}x{i}",
            "type": "function",
            "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"},
        }
        if "extra_content" in dumped:
            call["extra_content"] = dumped["extra_content"]
        calls.append(call)
    return {"role": "assistant", "content": msg.content or "", "tool_calls": calls}


NUDGE = ("Nu ai apelat niciun instrument, deci valorile nu sunt verificate. Dacă întrebarea cere date meteo, "
         "apelează acum instrumentele (începe cu geocode). Dacă nu e o întrebare meteo sau ai nevoie de o precizare "
         "de la utilizator, repetă exact răspunsul anterior.")
NUDGE_GEOCODE = ("Cererea de date a fost respinsă pentru că nu ai apelat `geocode`. Apelează acum `geocode` cu numele locului "
                 "din întrebare, apoi repetă cererea cu coordonatele primite. Nu cere coordonate utilizatorului.")


def place_names(evidence) -> list:
    """Locurile pentru care s-au cerut efectiv date (coordonatele din geocode potrivite cu cele ale datelor)."""
    found = [e["location"] for e in evidence if isinstance(e, dict) and e.get("status") == "unique" and e.get("location")]
    used = [e.get("location") or {} for e in evidence
            if isinstance(e, dict) and e.get("ok") and e.get("type") in ("forecast", "history")]
    names = []
    for g in found:
        near = any(abs(g["latitude"] - u.get("latitude", 999)) + abs(g["longitude"] - u.get("longitude", 999)) < 0.5
                   for u in used)
        label = ", ".join(x for x in (g.get("name"), g.get("country")) if x)
        if near and label not in names:
            names.append(label)
    return names


def source_line(evidence) -> str:
    """Sursa și intervalul datelor, scrise în cod ca să nu depindă de model."""
    periods = [e["period"] for e in evidence
               if isinstance(e, dict) and e.get("ok") and e.get("type") in ("forecast", "history") and e.get("period")]
    if not periods:
        return ""
    spans = sorted({f"{p['start']} → {p['end']}" for p in periods})
    places = place_names(evidence)
    where = "; loc: " + ", ".join(places) if places else ""
    return "Date: Open-Meteo" + where + "; interval: " + ", ".join(spans) + "."


@dataclass
class AgentResult:
    answer: str                    # răspuns complet (cu notele de verificare atașate)
    raw_answer: str                # răspunsul modelului, fără note
    steps: int                     # apeluri către model (inclusiv cel cu răspunsul final)
    tool_calls: list = field(default_factory=list)   # [(nume, argumente)]
    evidence: list = field(default_factory=list)     # rezultatele instrumentelor (complete)
    verification: dict | None = None
    weekday_warning: str = ""
    hit_limit: bool = False
    elapsed: float = 0.0
    provider: str = ""
    model: str = ""
    failovers: list = field(default_factory=list)    # [(furnizor_vechi, furnizor_nou, eroare)]


class Agent:
    def __init__(self, llms, session, tools, max_steps, verify, verbose=False, failover=False, on_event=None,
                 tool_result_max_chars=TOOL_RESULT_MAX_CHARS):
        self.session = session
        self.tools = tools
        self.max_steps = max(1, int(max_steps))
        self.verify = verify
        self.verbose = verbose
        self.on_event = on_event
        self.tool_result_max_chars = tool_result_max_chars
        self.set_llms(llms, failover)

    def set_llms(self, llms, failover):
        """Primul furnizor e cel activ; ceilalți sunt rezerve folosite doar dacă `failover` e activ."""
        self.llm = llms[0]
        self.fallbacks = list(llms[1:]) if failover else []

    def _emit(self, kind, *args):
        if self.on_event:
            self.on_event(kind, *args)

    async def call_tool(self, name: str, args) -> dict:
        """Execută un instrument MCP. Orice eroare devine un dicționar {"ok": false, ...} trimis modelului."""
        if not isinstance(args, dict):
            return {"ok": False, "error_type": "invalid_input", "error": "Argumentele trebuie să fie un obiect JSON."}
        try:
            res = await self.session.call_tool(name, args)
            text = "".join(c.text for c in res.content if getattr(c, "type", "") == "text")
            if res.isError:
                return {"ok": False, "error_type": "tool_error", "error": text or "eroare necunoscută a instrumentului"}
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                return {"ok": True, "raw": text}
            return data if isinstance(data, dict) else {"ok": True, "result": data}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error_type": "tool_exception", "error": f"{type(e).__name__}: {e}"}

    async def ask(self, question: str, history=None) -> AgentResult:
        """Răspunde la o întrebare. La o eroare definitivă a furnizorului (după retry), dacă există rezerve,
        întrebarea se reia de la capăt pe următorul furnizor (rezultatele instrumentelor vin din cache)."""
        t0 = time.time()
        failovers = []
        while True:
            try:
                res = await self._run(question, history)
                break
            except Exception as e:  # noqa: BLE001
                if not self.fallbacks:
                    raise
                old, self.llm = self.llm, self.fallbacks.pop(0)
                failovers.append((old.name, self.llm.name, f"{type(e).__name__}"))
                self._emit("failover", old.name, self.llm.name, e)
        res.elapsed, res.failovers = time.time() - t0, failovers
        return res

    async def _run(self, question: str, history) -> AgentResult:
        llm = self.llm
        messages = [{"role": "system", "content": system_prompt()}]
        messages += history or []
        messages.append({"role": "user", "content": question})

        tool_calls, evidence = [], []
        answer, hit_limit, nudged, steps = "", False, False, 0

        while True:
            if steps >= self.max_steps:
                hit_limit = True
                answer = (f"Am atins limita de {self.max_steps} pași (MAX_STEPS) fără un răspuns final. "
                          "Reformulează întrebarea mai simplu sau mărește MAX_STEPS în .env.")
                break
            steps += 1
            self._emit("phase", f"Gândesc ({llm.name}, pasul {steps}/{self.max_steps})")
            msg = await asyncio.to_thread(llm.chat, messages, self.tools)

            if not msg.tool_calls:
                answer = msg.content or ""
                # Modelele mici răspund uneori „din memorie”, fără niciun instrument: le reamintim o singură dată
                # regula 1, doar dacă mai există pași disponibili. La fel dacă renunță după coordonate respinse.
                rejected = bool(evidence) and evidence[-1].get("error_type") == "not_geocoded"
                from_memory = not tool_calls and not answer.lstrip().lower().startswith("nu pot răspunde")
                if (rejected or from_memory) and not nudged and steps < self.max_steps:
                    nudged = True
                    messages += [{"role": "assistant", "content": answer},
                                 {"role": "user", "content": NUDGE_GEOCODE if rejected else NUDGE}]
                    continue
                break

            messages.append(assistant_message(msg, steps))
            for call in messages[-1]["tool_calls"]:
                name, raw = call["function"]["name"], call["function"]["arguments"]
                self._emit("phase", f"Rulez instrumentul {name}")
                try:
                    args = json.loads(raw or "{}")
                except json.JSONDecodeError:
                    args = None
                if args is None:
                    args, result = {}, {"ok": False, "error_type": "invalid_input",
                                        "error": f"Argumente JSON invalide: {raw[:200]}"}
                else:
                    result = await self.call_tool(name, args)
                self._emit("tool", name, args, result)
                tool_calls.append((name, args))
                evidence.append(result)
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": for_model(result, self.tool_result_max_chars)})

        final, verification, weekday_warning = answer, None, ""
        if not hit_limit:
            if self.verify and any(ch.isdigit() for ch in answer):
                self._emit("phase", "Verific valorile numerice")
                try:
                    verification = await asyncio.to_thread(verify_answer, llm, answer, evidence)
                    final += verification["text"]
                except Exception as e:  # noqa: BLE001
                    verification = {"available": False}
                    final += f"\n\nVerificare numerică: indisponibilă ({type(e).__name__})."
            weekday_warning = check_weekdays(answer).strip()  # zilele săptămânii, verificate în cod
            if weekday_warning:
                final += "\n\n" + weekday_warning
        source = source_line(evidence)
        if source and not hit_limit:
            answer += "\n\n" + source
            final += "\n\n" + source
        return AgentResult(final, answer, steps, tool_calls, evidence, verification, weekday_warning,
                           hit_limit, 0.0, llm.name, llm.model)


@asynccontextmanager
async def open_agent(llms=None, provider="auto", verify=True, verbose=False, failover=None, on_event=None):
    """Pornește serverul MCP ca subproces (stdio) și returnează un Agent conectat la el.

    `llms`: listă de furnizori deja verificați; dacă lipsește, se aleg după `provider`.
    `failover`: dacă e True, la eroare agentul trece pe următorul furnizor din listă.
    """
    if llms is None:
        llms = select_providers(provider)
    if failover is None:
        failover = provider == "auto" and len(llms) > 1
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(ROOT / "mcp_server" / "server.py")],
        env=dict(os.environ),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = to_openai_tools((await session.list_tools()).tools)
            max_steps = env_int("MAX_STEPS", 10, minimum=1)
            max_chars = env_int("TOOL_RESULT_MAX_CHARS", TOOL_RESULT_MAX_CHARS, minimum=0)
            yield Agent(llms, session, tools, max_steps, verify, verbose, failover, on_event, max_chars)
