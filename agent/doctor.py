"""Diagnostic: ./meteo doctor (meteo.cmd doctor pe Windows) — verifică tot ce are nevoie aplicația și spune ce lipsește."""
import asyncio
import importlib
import os
import re
import sys

import httpx
from rich.table import Table

from .core import ROOT
from .llm_client import check_all, env_int
from .ui import make_console

OK, BAD, WARN = "[green]✓[/green]", "[red]✗[/red]", "[yellow]![/yellow]"
WINDOWS = sys.platform.startswith("win")
LAUNCHER = r"meteo.cmd" if WINDOWS else "./meteo"
SECRET_PATTERNS = [r"AIza[0-9A-Za-z_\-]{20,}", r"AQ\.[0-9A-Za-z_\-]{20,}", r"mstrl_[0-9A-Za-z_\-]{10,}",
                   r"sk-[0-9A-Za-z]{20,}", r"hf_[0-9A-Za-z]{20,}"]


async def _mcp_check():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "mcp_server" / "server.py")], env=dict(os.environ))
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            return [t.name for t in (await s.list_tools()).tools]


def ollama_context(base_url):
    """Contextul cu care rulează modelele Ollama încărcate (din /api/ps), sau None dacă nu se poate afla."""
    host = base_url.rstrip("/").removesuffix("/v1")
    try:
        models = httpx.get(f"{host}/api/ps", timeout=3).json().get("models", [])
        return min((m.get("context_length") for m in models if m.get("context_length")), default=None)
    except Exception:  # noqa: BLE001
        return None


def main():
    console = make_console()
    rows, critical = [], []

    def add(name, status, detail, hint="", essential=True):
        """status: True (ok), False (problemă) sau 'warn'."""
        mark = WARN if status == "warn" else (OK if status else BAD)
        rows.append((name, mark, detail, "" if status is True else hint))
        if status is False and essential:
            critical.append(name)

    v = sys.version_info
    add("Python", v >= (3, 10), f"{v.major}.{v.minor}.{v.micro}", "Ai nevoie de Python 3.10+ (python.org)")

    for pkg in ("mcp", "openai", "httpx", "dotenv", "rich", "streamlit"):
        try:
            m = importlib.import_module(pkg)
            add(f"Pachet {pkg}", True, getattr(m, "__version__", "instalat"))
        except ImportError:
            add(f"Pachet {pkg}", False, "lipsește", "Rulează: pip install -r requirements.txt")

    env = ROOT / ".env"
    add("Fișier .env", env.exists(), "găsit" if env.exists() else "lipsește",
        "Copiază .env.example în .env" + (" (copy .env.example .env)" if WINDOWS else " (cp .env.example .env)"))

    example = (ROOT / ".env.example").read_text(encoding="utf-8") if (ROOT / ".env.example").exists() else ""
    leaked = [p for p in SECRET_PATTERNS if re.search(p, example)]
    add(".env.example fără secrete", not leaked, "curat" if not leaked else "conține chei reale!",
        "Șterge cheile din .env.example (pune-le doar în .env)")

    statuses = check_all()
    for s in statuses:
        detail = f"{s['model'] or '—'} ({'local' if s['local'] else 'cloud'})" if s["ok"] else s["reason"]
        add(f"Furnizor {s['name']}", True if s["ok"] else "warn", detail, "", essential=False)
        if s["ok"] and s["name"] == "ollama":
            ctx = ollama_context(s["llm"].base_url)
            if ctx and ctx < 8192:
                add("Context Ollama", "warn", f"{ctx} tokeni",
                    "Recomandat ≥ 8192: setează OLLAMA_CONTEXT_LENGTH=16384 și repornește Ollama", essential=False)
            elif ctx:
                add("Context Ollama", True, f"{ctx} tokeni")
    working = [s for s in statuses if s["ok"]]
    local = [s for s in working if s["local"]]
    add("Cel puțin un furnizor", bool(working), f"{len(working)} funcțional(i)",
        "Configurează o cheie în .env sau pornește Ollama / LM Studio")
    add("Cerință: 2 furnizori, unul local", True if len(working) >= 2 and local else "warn",
        ", ".join(s["name"] for s in working) or "—", "Proiectul cere cel puțin doi furnizori, dintre care unul local",
        essential=False)

    try:
        r = httpx.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": "Suceava", "count": 1}, timeout=8)
        add("Open-Meteo", r.status_code == 200, f"HTTP {r.status_code}", "Verifică conexiunea la internet")
    except Exception as e:  # noqa: BLE001
        add("Open-Meteo", False, type(e).__name__, "Verifică conexiunea la internet")

    try:
        tools = asyncio.run(_mcp_check())
        add("Server MCP", len(tools) == 4, f"{len(tools)} instrumente: {', '.join(tools)}", "Serverul nu a pornit corect")
    except Exception as e:  # noqa: BLE001
        add("Server MCP", False, f"{type(e).__name__}: {e}", f"Rulează: {LAUNCHER} inspector pentru detalii")

    add("MAX_STEPS", True, str(env_int("MAX_STEPS", 10, minimum=1)))

    cache_dir = ROOT / ".cache"
    try:
        cache_dir.mkdir(exist_ok=True)
        probe = cache_dir / ".write-test"
        probe.write_text("ok")
        probe.unlink()
        add("Cache", True, str(cache_dir.relative_to(ROOT)))
    except OSError as e:
        add("Cache", "warn", str(e), "Verifică permisiunile folderului (agentul merge și fără cache)", essential=False)

    t = Table(title="Meteo Agent · diagnostic", header_style="bold")
    for c in ("Verificare", "", "Detalii", "Sugestie"):
        t.add_column(c)
    for name, mark, detail, hint in rows:
        t.add_row(name, mark, detail, f"[dim]{hint}[/dim]")
    console.print(t)
    if critical:
        console.print(f"\n[red]Probleme care blochează aplicația:[/red] {', '.join(critical)}")
        sys.exit(1)
    console.print(f"\n[green]Totul e în regulă. Pornește cu {LAUNCHER}[/green]")


if __name__ == "__main__":
    main()
