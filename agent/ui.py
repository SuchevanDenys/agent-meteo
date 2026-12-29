"""Interfața din terminal (biblioteca `rich`): banner, meniu, pași, tabele, răspuns, verificare."""
import os
import sys
from contextlib import contextmanager

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

EXEMPLE = [
    "Unde e mai bine să fac o drumeție sâmbătă: Suceava, Brașov sau Cluj?",
    "A fost luna trecută mai ploioasă decât media la Iași?",
    "Va ploua mâine la Timișoara?",
    "Care a fost temperatura maximă la Cluj-Napoca în ultimele 7 zile?",
]

COMENZI = [
    ("/help", "arată acest ajutor"),
    ("/provider", "schimbă furnizorul de model (Gemini, Ollama...)"),
    ("/verbose", "arată / ascunde argumentele apelurilor de instrumente"),
    ("/verify", "pornește / oprește verificarea numerică"),
    ("/clear", "începe o conversație nouă"),
    ("/exit", "ieșire"),
]

INDICATORI = {
    "temp_max_c": "Temp. max °C", "temp_min_c": "Temp. min °C", "temp_mean_c": "Temp. medie °C",
    "precipitation_mm": "Precipitații mm", "precip_probability_pct": "Probabilitate ploaie %",
    "wind_max_kmh": "Vânt max km/h",
}


def make_console():
    """Consola `rich` comună (UI, doctor, evaluare).

    Cu FORCE_COLOR setat (ex. scripts/capture.py), ieșirea e ANSI chiar și pe Windows, unde altfel `rich`
    ar colora prin API-ul consolei Win32 și culorile s-ar pierde la redirecționare.
    """
    if os.getenv("FORCE_COLOR"):
        return Console(force_terminal=True, legacy_windows=False, color_system="truecolor")
    return Console()


def _num(v, nd=1):
    return "–" if v is None else f"{v:.{nd}f}"


def _temp(v):
    """Temperatură colorată: albastru sub 0 °C, roșu peste 25 °C."""
    if v is None:
        return "–"
    style = "blue" if v <= 0 else ("red" if v >= 25 else "")
    return Text(f"{v:.1f}", style=style)


# ---------------------------------------------------------------- comune pentru terminal și interfața grafică
def place_label(places, lat, lon):
    """Numele locului cel mai apropiat din `places` [(lat, lon, nume)], sau coordonatele."""
    best = min(places, key=lambda p: abs(p[0] - lat) + abs(p[1] - lon), default=None)
    if best and abs(best[0] - lat) + abs(best[1] - lon) < 0.5:
        return best[2]
    return f"{lat:.2f}, {lon:.2f}"


def describe_tool(name, args, res, places):
    """Descrie un apel de instrument: (nivel 'ok' | 'warn' | 'error', subiect, detaliu). Reține în `places` locurile geocodate."""
    if not res.get("ok", True):
        return "error", args.get("oras") or args.get("lat", ""), res.get("error", "eroare")
    if name == "geocode":
        found = [res["location"]] if res.get("location") else res.get("candidates", [])
        places += [(p["latitude"], p["longitude"], p["name"]) for p in found]
        what = args.get("oras", "")
        if res.get("status") == "unique":
            loc = res["location"]
            return "ok", what, ", ".join(x for x in (loc["name"], loc.get("admin1"), loc.get("country")) if x)
        if res.get("status") == "ambiguous":
            return "warn", what, f"ambiguu ({len(found)} variante)"
        return "warn", what, f"doar în {found[0].get('country')} — cer confirmare"
    if name in ("get_forecast", "get_history"):
        p, loc = res.get("period") or {}, res.get("location") or {}
        kind = "prognoză" if name == "get_forecast" else "istoric"
        return ("ok", place_label(places, loc.get("latitude", 0), loc.get("longitude", 0)),
                f"{kind} {p.get('start')} → {p.get('end')}")
    if name == "summarize_series":
        return ("ok", f"{res.get('count')} valori",
                f"min {res.get('min')} · max {res.get('max')} · medie {res.get('mean')} · total {res.get('total')}")
    return "ok", "", ""


def unique_series(evidence):
    """Rezultatele get_forecast / get_history reușite, fără repetări (același loc și interval)."""
    out = {}
    for ev in evidence:
        if not isinstance(ev, dict) or not ev.get("ok") or ev.get("type") not in ("forecast", "history"):
            continue
        loc, per = ev.get("location") or {}, ev.get("period") or {}
        key = (ev["type"], round(loc.get("latitude") or 0, 2), round(loc.get("longitude") or 0, 2),
               per.get("start"), per.get("end"))
        out.setdefault(key, ev)
    return list(out.values())


class UI:
    def __init__(self, verbose=False):
        self.console = make_console()
        self.verbose = verbose
        self.places = []        # [(lat, lon, etichetă)] din rezultatele geocode, ca să etichetăm tabelele
        self._status = None

    # ------------------------------------------------------------ mesaje simple
    def log(self, msg):
        self.console.print(f"[dim]↻ {msg}[/dim]")

    def error(self, msg, hint=None):
        self.console.print(Panel(msg + (f"\n[dim]{hint}[/dim]" if hint else ""), title="Eroare", border_style="red"))

    def info(self, msg):
        self.console.print(f"[dim]{msg}[/dim]")

    def banner(self, llm, max_steps, country, verify):
        t = Text()
        t.append("Meteo Agent", style="bold cyan")
        t.append("  ·  MCP + LLM + Open-Meteo\n", style="dim")
        t.append(f"Furnizor: {llm.name} · {llm.model}\n")
        t.append(f"Țară implicită: {country} · MAX_STEPS: {max_steps} · verificare numerică: {'da' if verify else 'nu'}\n", style="dim")
        t.append("Scrie o întrebare sau /help. Exemplu: ", style="dim")
        t.append(EXEMPLE[0], style="italic")
        self.console.print(Panel(t, border_style="cyan"))

    def help(self):
        t = Table(show_header=False, box=None, padding=(0, 2))
        for cmd, desc in COMENZI:
            t.add_row(f"[bold]{cmd}[/bold]", desc)
        self.console.print(Panel(t, title="Comenzi", border_style="cyan"))
        self.console.print("[bold]Exemple de întrebări:[/bold]")
        for e in EXEMPLE:
            self.console.print(f"  • {e}")

    # ------------------------------------------------------------ meniul de furnizori
    def choose_provider(self, statuses):
        """Afișează furnizorii și lasă utilizatorul să aleagă. Returnează (llms, failover)."""
        t = Table(title="Furnizori de model", title_style="bold", header_style="bold")
        t.add_column("#", justify="right")
        t.add_column("Furnizor")
        t.add_column("Tip")
        t.add_column("Model")
        t.add_column("Stare")
        for i, s in enumerate(statuses, 1):
            stare = "[green]✓ disponibil[/green]" if s["ok"] else f"[red]✗[/red] [dim]{s['reason']}[/dim]"
            if s["ok"] and s["llm"].note:
                stare += f"\n[yellow]! {s['llm'].note}[/yellow]"
            t.add_row(str(i), s["name"], "local" if s["local"] else "cloud", s["model"] or "—", stare)
        self.console.print(t)
        working = [s for s in statuses if s["ok"]]
        if not working:
            raise RuntimeError("Niciun furnizor funcțional. Rulează doctorul (./meteo doctor) ca să vezi ce lipsește.")
        valid = [str(i) for i, s in enumerate(statuses, 1) if s["ok"]]
        while True:
            ans = self.console.input(
                f"Alege furnizorul [bold]{'/'.join(valid)}[/bold] sau Enter = automat (cu rezervă): ").strip().lower()
            if ans in ("", "auto"):
                return [s["llm"] for s in working], len(working) > 1
            if ans in valid:
                return [statuses[int(ans) - 1]["llm"]], False
            self.console.print("[yellow]Alegere invalidă.[/yellow]")

    # ------------------------------------------------------------ progres în timpul unei întrebări
    @contextmanager
    def thinking(self):
        if not sys.stdout.isatty():  # ieșire redirecționată (capturi, evaluare): fără animație
            yield
            return
        with self.console.status("Gândesc...", spinner="dots") as st:
            self._status = st
            try:
                yield
            finally:
                self._status = None

    def handle_event(self, kind, *args):
        """Primește evenimente de la agent: faze, apeluri de instrumente, schimbare de furnizor."""
        if kind == "phase" and self._status:
            self._status.update(args[0] + "...")
        elif kind == "failover":
            old, new, err = args
            self.console.print(f"[yellow]↻ {old} a eșuat ({type(err).__name__}); reiau întrebarea cu {new}[/yellow]")
        elif kind == "tool":
            self._print_tool(*args)

    def _print_tool(self, name, args, res):
        level, what, detail = describe_tool(name, args, res, self.places)
        mark, style = {"ok": ("[green]✓[/green]", ""), "warn": ("[yellow]![/yellow]", "yellow"),
                       "error": ("[red]✗[/red]", "red")}[level]
        if style:
            detail = f"[{style}]{detail}[/{style}]"
        cache = " [dim]· cache[/dim]" if res.get("cached") else ""
        self.console.print(f"{mark} [bold]{name}[/bold] {what} [dim]→[/dim] {detail}{cache}")
        if self.verbose:
            self.console.print(f"  [dim]{args}[/dim]")

    # ------------------------------------------------------------ rezultatul final
    def show_result(self, res):
        self.show_tables(res.evidence)
        subtitle = f"{res.provider} · {res.model} · {res.steps} pași · {res.elapsed:.0f}s"
        if getattr(res, "failovers", None):
            subtitle = "rezervă · " + subtitle
        style = "yellow" if res.hit_limit else "cyan"
        self.console.print(Panel(Markdown(res.raw_answer or "(fără răspuns)"), title="Răspuns", subtitle=subtitle,
                                 subtitle_align="right", border_style=style, padding=(1, 2)))
        self.show_verification(res)

    def show_tables(self, evidence):
        for ev in unique_series(evidence):
            self._table(ev)

    def _table(self, ev):
        loc, per = ev.get("location") or {}, ev.get("period") or {}
        label = place_label(self.places, loc.get("latitude") or 0, loc.get("longitude") or 0)
        kind = "Prognoză" if ev["type"] == "forecast" else "Istoric"
        title = f"{label} · {kind} {per.get('start')} → {per.get('end')}"
        rows = ev.get("daily")
        if rows and ev["type"] == "forecast":
            t = Table(title=title, caption="Sursa: Open-Meteo", header_style="bold")
            for c, j in (("Data", "left"), ("Zi", "left"), ("Condiții", "left"), ("Max °C", "right"),
                         ("Min °C", "right"), ("Precip. mm", "right"), ("Prob. %", "right"), ("Vânt km/h", "right")):
                t.add_column(c, justify=j, no_wrap=c in ("Data", "Zi"))
            for r in rows:
                t.add_row(r["date"], r.get("weekday", ""), r["conditions"], _temp(r["temp_max_c"]), _temp(r["temp_min_c"]),
                          _num(r["precipitation_mm"]), _num(r["precip_probability_pct"], 0), _num(r["wind_max_kmh"]))
        elif rows:
            t = Table(title=title, caption="Sursa: Open-Meteo (arhivă)", header_style="bold")
            for c, j in (("Data", "left"), ("Zi", "left"), ("Max °C", "right"), ("Min °C", "right"),
                         ("Medie °C", "right"), ("Precip. mm", "right")):
                t.add_column(c, justify=j, no_wrap=c in ("Data", "Zi"))
            for r in rows:
                t.add_row(r["date"], r.get("weekday", ""), _temp(r["temp_max_c"]), _temp(r["temp_min_c"]),
                          _temp(r["temp_mean_c"]), _num(r["precipitation_mm"]))
        else:  # interval lung: doar sumarul
            t = Table(title=title, caption="Sursa: Open-Meteo (arhivă) · rezumat calculat în cod", header_style="bold")
            for c, j in (("Indicator", "left"), ("Min", "right"), ("Max", "right"), ("Medie", "right"), ("Total", "right")):
                t.add_column(c, justify=j)
            for key, s in (ev.get("summary") or {}).items():
                if isinstance(s, dict):
                    total = _num(s["total"]) if key == "precipitation_mm" else "–"
                    t.add_row(INDICATORI.get(key, key), _num(s["min"]), _num(s["max"]), _num(s["mean"]), total)
        self.console.print(t)

    def show_verification(self, res):
        v, lines, style = res.verification, [], "green"
        if v and v.get("available"):
            if v["total"] == 0:
                lines.append("Răspunsul nu conține valori numerice de verificat.")
                style = "dim"
            else:
                lines.append(f"✓ {v['confirmed']}/{v['total']} valori confirmate de datele instrumentelor")
                derived = [c for c in v["claims"] if c["status"] == "derivat"]
                if derived:
                    lines.append("  (derivate prin calcul: " + ", ".join(f"{c['value']} {c['unit']}".strip() for c in derived) + ")")
            for r in v["unconfirmed"]:
                lines.append(f"✗ neconfirmat: {r['value']} {r['unit']} ({r['text']})".replace("  ", " "))
                style = "yellow"
        elif v is not None:
            lines.append("Verificarea numerică nu a putut rula.")
            style = "dim"
        if res.weekday_warning:
            lines.append("✗ " + res.weekday_warning.replace("ATENȚIE – ", ""))
            style = "yellow"
        if lines:
            self.console.print(Panel("\n".join(lines), title="Verificare", border_style=style))
