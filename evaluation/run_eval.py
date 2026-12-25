"""Rulează cazurile din cases.json și produce un tabel Markdown cu rezultate.

Folosire:
    ./meteo eval --provider ollama
    ./meteo eval --provider gemini --delay 5        # pauză între cazuri (limitele gratuite de cereri)
    ./meteo eval --provider mistral --cases 1,4,8   # doar câteva cazuri
Rezultatul se salvează în evaluation/results_<furnizor>.md.
"""
import argparse
import asyncio
import json
import re
import time
from datetime import datetime
from pathlib import Path

from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

from agent.core import open_agent
from agent.llm_client import select_providers
from agent.ui import make_console

HERE = Path(__file__).resolve().parent


def evaluate(case, res):
    """Compară rezultatul cu așteptările cazului. Returnează lista de probleme (goală = trecut)."""
    names = [n for n, _ in res.tool_calls]
    problems = []
    for t in case.get("must_call", []):
        if t not in names:
            problems.append(f"nu a apelat {t}")
    for t, n in case.get("min_calls", {}).items():
        if names.count(t) < n:
            problems.append(f"{t}: {names.count(t)}/{n} apeluri")
    for t in case.get("must_not_call", []):
        if t in names:
            problems.append(f"a apelat {t}")
    for pat in case.get("must_match", []):
        if not re.search(pat, res.raw_answer, re.I):
            problems.append(f"lipsește /{pat}/")
    for pat in case.get("must_not_match", []):
        if re.search(pat, res.raw_answer, re.I):
            problems.append(f"conține /{pat}/")
    if res.hit_limit:
        problems.append("a atins MAX_STEPS")
    return problems


def cell(text):
    return text.replace("|", "/").replace("\n", " ")


async def main():
    ap = argparse.ArgumentParser(description="Evaluarea agentului pe cazurile din cases.json")
    ap.add_argument("--provider", default="auto", help="gemini | mistral | ollama | lmstudio | auto")
    ap.add_argument("--delay", type=float, default=0, help="pauză în secunde între cazuri (limite de cereri)")
    ap.add_argument("--cases", default="", help="doar aceste id-uri, ex. 1,4,8")
    args = ap.parse_args()
    console = make_console()
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    if args.cases:
        wanted = {int(x) for x in args.cases.split(",") if x.strip()}
        cases = [c for c in cases if c["id"] in wanted]
    llms = select_providers(args.provider)[:1]  # în evaluare nu folosim rezerve: vrem rezultatul unui singur model

    rows, passed, times = [], 0, []
    progress = Progress(SpinnerColumn(), TextColumn("{task.description}"), BarColumn(),
                        TextColumn("{task.completed}/{task.total}"), TimeElapsedColumn(), console=console)
    async with open_agent(llms=llms, verify=True, failover=False) as agent:
        label = f"{agent.llm.name} ({agent.llm.model})"
        with progress:
            task = progress.add_task("pregătesc", total=len(cases))
            for case in cases:
                progress.update(task, description=f"caz {case['id']}: {case['question'][:48]}")
                t0 = time.time()
                verif = ""
                try:
                    res = await agent.ask(case["question"])
                    problems = evaluate(case, res)
                    steps = res.steps
                    if res.verification and res.verification.get("available"):
                        verif = f"{res.verification['confirmed']}/{res.verification['total']}"
                except Exception as e:  # noqa: BLE001
                    problems, steps = [f"eroare: {type(e).__name__}: {str(e)[:120]}"], 0
                elapsed = time.time() - t0
                times.append(elapsed)
                ok = not problems
                passed += ok
                rows.append(f"| {case['id']} | {cell(case['category'])} | {cell(case['question'])} | "
                            f"{'✅ OK' if ok else '❌ EȘEC'} | {steps} | {elapsed:.0f}s | {verif or '-'} | "
                            f"{cell('; '.join(problems)) or '-'} |")
                console.print(f"{'[green]✓[/green]' if ok else '[red]✗[/red]'} caz {case['id']:>2} "
                              f"[dim]{elapsed:5.0f}s  {'; '.join(problems)}[/dim]")
                progress.advance(task)
                if args.delay:
                    await asyncio.sleep(args.delay)

    avg = sum(times) / len(times) if times else 0
    total_line = f"**Total: {passed}/{len(cases)} cazuri trecute · timp mediu {avg:.0f}s/caz.**"
    table = (f"## Rezultate evaluare – {label}\n\n"
             f"Rulat la {datetime.now():%Y-%m-%d %H:%M} · MAX_STEPS={agent.max_steps} · verificare numerică activă\n\n"
             "| # | Categorie | Întrebare | Rezultat | Pași | Timp | Valori confirmate | Observații |\n"
             "|---|---|---|---|---|---|---|---|\n" + "\n".join(rows) + f"\n\n{total_line}\n")
    out = HERE / f"results_{agent.llm.name}.md"
    out.write_text(table, encoding="utf-8")
    console.print(f"\n[bold]Total: {passed}/{len(cases)} cazuri trecute · timp mediu {avg:.0f}s/caz.[/bold]  "
                  f"Tabel salvat în [cyan]{out.relative_to(HERE.parent)}[/cyan]")


if __name__ == "__main__":
    asyncio.run(main())
