"""Capturi de ecran curate (SVG) pentru raport și video, generate direct din ieșirea comenzilor.

Folosire (din rădăcina proiectului, cu mediul virtual):
    python scripts/capture.py                 # toate scenele
    python scripts/capture.py doctor cloud    # doar câteva
    python scripts/capture.py --list

Fiecare scenă rulează o comandă reală, cu culori forțate și lățime fixă, și salvează rezultatul în
docs/screenshots/<nume>.svg (se deschide în orice browser; pentru PNG: deschide SVG-ul și fă screenshot / Print).
Scenele care cer un furnizor indisponibil sunt marcate ca eșuate, fără să le oprească pe celelalte.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

from rich.console import Console
from rich.text import Text

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "screenshots"
PY = sys.executable
WIDTH = 110

NPX = "npx.cmd" if os.name == "nt" else "npx"
INSPECTOR = [NPX, "-y", "@modelcontextprotocol/inspector", "--cli", PY, "mcp_server/server.py"]

# nume -> (titlu, comanda). Comenzile care încep cu "-m" rulează cu Python-ul din mediul virtual.
SCENES = {
    "00a-inspector-tools": ("MCP Inspector (CLI): serverul MCP testat separat – tools/list",
                            [*INSPECTOR, "--method", "tools/list"], "tools"),
    "00b-inspector-call": ("MCP Inspector (CLI): tools/call geocode Springfield -> ambiguous",
                           [*INSPECTOR, "--method", "tools/call", "--tool-name", "geocode", "--tool-arg", "oras=Springfield"]),
    "01-doctor": ("Diagnostic: furnizori, server MCP, cache", ["-m", "agent.doctor"]),
    "02-unit-tests": ("Teste unitare offline", ["-m", "evaluation.test_units"]),
    "03-cloud-compare": ("Gemini (cloud): comparație între 3 orașe", [
        "-m", "agent", "--provider", "gemini", "--once",
        "Unde e mai bine să fac o drumeție sâmbătă: Suceava, Brașov sau Cluj?"]),
    "04-local-forecast": ("Ollama (local): prognoză pentru mâine", [
        "-m", "agent", "--provider", "ollama", "--once", "Va ploua mâine la Timișoara?"]),
    "05-history-average": ("Istoric vs. medie multianuală (get_history + summary)", [
        "-m", "agent", "--provider", "ollama", "--once", "A fost luna trecută mai ploioasă decât media la Iași?"]),
    "06-ambiguous": ("Loc ambiguu: agentul cere precizare", [
        "-m", "agent", "--provider", "ollama", "-v", "--once", "Ce temperatură e acum în Springfield?"]),
    "07-not-found": ("Loc inexistent: eroare returnată ca date", [
        "-m", "agent", "--provider", "ollama", "-v", "--once", "Cum e vremea în Zorgonopolis?"]),
    "08-out-of-range": ("Interval invalid (înainte de 1940)", [
        "-m", "agent", "--provider", "ollama", "--once", "Ce temperatură medie a fost la Suceava în iulie 1900?"]),
    "09-cache-hit": ("Cache SQLite: a doua rulare vine din cache", [
        "-m", "agent", "--provider", "ollama", "--no-verify", "--once", "Va ploua mâine la Timișoara?"]),
}


def only_tools(text):
    """Din JSON-ul tools/list păstrează doar numele, descrierea și parametrii (fără schemele complete)."""
    import json
    try:
        tools = json.loads(text)["tools"]
    except (ValueError, KeyError):
        return text
    out = []
    for t in tools:
        params = ", ".join(t.get("inputSchema", {}).get("properties", {}))
        out.append(f"\x1b[1;36m{t['name']}\x1b[0m({params})")
        out += [f"    {line.strip()}" for line in (t.get("description") or "").splitlines() if line.strip()]
    return "\n".join(out) + f"\n\n{len(tools)} instrumente\n"


FILTERS = {"tools": only_tools}


def run(name, title, args, filt=None):
    env = dict(os.environ, FORCE_COLOR="1", COLUMNS=str(WIDTH), PYTHONIOENCODING="utf-8", PYTHONWARNINGS="ignore",
               TTY_COMPATIBLE="1")
    t0 = time.time()
    cmd = [PY, *args] if args[0] == "-m" else args
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=900, shell=False)
    elapsed = time.time() - t0
    if args[:2] == ["-m", "agent"]:
        shown = "$ meteo " + " ".join(a if " " not in a else f'"{a}"' for a in args[2:])
    elif args[0] == "-m":
        shown = "$ python " + " ".join(args)
    else:
        shown = "$ npx @modelcontextprotocol/inspector --cli python mcp_server/server.py " + " ".join(args[len(INSPECTOR):])
    shown += "\n"
    console = Console(record=True, width=WIDTH, force_terminal=True, color_system="truecolor", file=open(os.devnull, "w", encoding="utf-8"))
    console.print(Text(shown, style="bold green"), end="")
    output = proc.stdout + proc.stderr
    if filt:
        output = FILTERS[filt](proc.stdout)
    console.print(Text.from_ansi(output))
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{name}.svg"
    console.save_svg(str(path), title=title)
    status = "ok" if proc.returncode == 0 else f"cod {proc.returncode}"
    print(f"  {name:<22} {status:<8} {elapsed:5.0f}s  -> {path.relative_to(ROOT)}")
    return proc.returncode == 0


def main():
    args = sys.argv[1:]
    if "--list" in args:
        for k, (title, _) in SCENES.items():
            print(f"{k:<22} {title}")
        return
    chosen = [k for k in SCENES if not args or any(a in k for a in args)]
    print(f"Capturez {len(chosen)} scene în {OUT.relative_to(ROOT)} ...")
    failed = [k for k in chosen if not run(k, *SCENES[k])]
    if failed:
        print("Scene cu cod de ieșire diferit de 0 (verifică SVG-ul):", ", ".join(failed))


if __name__ == "__main__":
    main()
