"""CLI-ul agentului.  Folosire:  ./meteo   sau   python -m agent [--provider ...] [--once "întrebare"]"""
import argparse
import asyncio
import os
import sys

try:  # istoric și săgeți în prompt
    import readline  # noqa: F401
except ImportError:
    pass

from . import llm_client
from .core import ROOT, open_agent  # noqa: F401  (ROOT încarcă și .env)
from .llm_client import check_all, select_providers
from .ui import UI


def parse_args():
    p = argparse.ArgumentParser(prog="meteo", description="Agent meteo (MCP + LLM + Open-Meteo)")
    p.add_argument("--provider", help="gemini | mistral | ollama | lmstudio | auto (implicit: PROVIDER din .env)")
    p.add_argument("--once", metavar="ÎNTREBARE", help="pune o singură întrebare și iese")
    p.add_argument("--no-verify", action="store_true", help="dezactivează verificarea numerică")
    p.add_argument("--no-menu", action="store_true", help="nu afișa meniul de furnizori la pornire")
    p.add_argument("-v", "--verbose", action="store_true", help="arată argumentele apelurilor de instrumente")
    return p.parse_args()


def error_hint(e):
    """Un sfat scurt pentru erorile frecvente de la furnizori."""
    name = type(e).__name__
    msg = str(e).lower()
    if name == "NotFoundError":
        return "Modelul nu există pentru acest furnizor. Verifică GEMINI_MODEL / OLLAMA_MODEL în .env sau schimbă cu /provider."
    if name == "RateLimitError" and "quota" in msg:
        return "Cota gratuită a modelului e epuizată. Alege alt model (GEMINI_MODEL) sau alt furnizor cu /provider."
    if "402" in msg or "payment" in msg:
        return "Contul furnizorului nu permite apeluri (plată / plan neactivat). Activează planul sau alege alt furnizor."
    if "503" in msg or "high demand" in msg:
        return "Modelul e supraîncărcat temporar. Reîncearcă, alege alt model sau pornește în modul auto (cu rezervă)."
    if "context length" in msg:
        return "Contextul modelului local e prea mic. Mărește-l (OLLAMA_CONTEXT_LENGTH=16384) sau scade TOOL_RESULT_MAX_CHARS."
    if name == "AuthenticationError" or name == "PermissionDeniedError":
        return "Cheia API pare greșită sau fără drepturi. Verifică-o în .env."
    if name in ("RateLimitError", "APIConnectionError", "APITimeoutError"):
        return "Problemă temporară de rețea sau limită de cereri. Încearcă din nou sau schimbă furnizorul cu /provider."
    return "Rulează ./meteo doctor pentru diagnostic."


async def choose(ui, requested):
    """Returnează (llms, failover) după ce utilizatorul alege din meniu sau după setările din .env."""
    if requested == "auto" and sys.stdin.isatty():
        with ui.console.status("Verific furnizorii..."):
            statuses = await asyncio.to_thread(check_all)
        return ui.choose_provider(statuses)
    llms = await asyncio.to_thread(select_providers, requested)
    return llms, requested == "auto" and len(llms) > 1


async def run_question(ui, agent, question, history=None):
    try:
        with ui.thinking():
            res = await agent.ask(question, history)
    except Exception as e:  # noqa: BLE001
        ui.error(f"{type(e).__name__}: {e}", error_hint(e))
        return None
    ui.show_result(res)
    return res


async def amain(args):
    ui = UI(verbose=args.verbose)
    llm_client.set_logger(ui.log)
    requested = args.provider or os.getenv("PROVIDER", "auto")
    verify = os.getenv("VERIFY", "1") == "1" and not args.no_verify

    try:
        if args.once or args.no_menu:
            llms = await asyncio.to_thread(select_providers, requested)
            failover = requested == "auto" and len(llms) > 1
        else:
            llms, failover = await choose(ui, requested)
    except RuntimeError as e:
        ui.error(str(e))
        return 1

    async with open_agent(llms=llms, verify=verify, verbose=args.verbose, failover=failover,
                          on_event=ui.handle_event) as agent:
        if args.once:
            await run_question(ui, agent, args.once)
            return 0

        ui.banner(agent.llm, agent.max_steps, os.getenv("DEFAULT_COUNTRY", "RO"), agent.verify)
        history = []
        while True:
            try:
                q = (await asyncio.to_thread(ui.console.input, "\n[bold cyan]>[/bold cyan] ")).strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not q:
                continue
            if q.startswith("/"):
                cmd = q.split()[0].lower()
                if cmd in ("/exit", "/quit", "/q"):
                    break
                elif cmd == "/help":
                    ui.help()
                elif cmd == "/clear":
                    history = []
                    ui.info("Conversație nouă.")
                elif cmd == "/verbose":
                    ui.verbose = not ui.verbose
                    ui.info(f"Mod detaliat: {'pornit' if ui.verbose else 'oprit'}")
                elif cmd == "/verify":
                    agent.verify = not agent.verify
                    ui.info(f"Verificare numerică: {'pornită' if agent.verify else 'oprită'}")
                elif cmd == "/provider":
                    try:
                        with ui.console.status("Verific furnizorii..."):
                            statuses = await asyncio.to_thread(check_all)
                        llms, failover = ui.choose_provider(statuses)
                        agent.set_llms(llms, failover)
                        ui.info(f"Furnizor activ: {agent.llm.name} · {agent.llm.model}")
                    except RuntimeError as e:
                        ui.error(str(e))
                else:
                    ui.info("Comandă necunoscută. Scrie /help.")
                continue

            res = await run_question(ui, agent, q, history)
            if res is not None:
                history += [{"role": "user", "content": q}, {"role": "assistant", "content": res.raw_answer}]
                history = history[-12:]
        ui.info("La revedere!")
    return 0


def main():
    try:
        sys.exit(asyncio.run(amain(parse_args())))
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
