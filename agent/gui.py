"""Interfața grafică (Streamlit):  ./meteo gui

Doar afișare: întrebările, instrumentele, verificarea și failover-ul sunt cele din agent.core. Agentul rulează
într-un fir separat și trimite evenimentele printr-o coadă, ca o apăsare de buton să nu-i întrerupă bucla asincronă.
"""
import asyncio
import os
import queue
import threading

import altair as alt
import pandas as pd
import streamlit as st

from agent import llm_client
from agent.__main__ import error_hint
from agent.core import open_agent
from agent.ui import EXEMPLE, INDICATORI, describe_tool, place_label, unique_series

EXEMPLE_GUI = EXEMPLE + ["Ce temperatură e acum în Springfield?", "Cât a plouat la București în decembrie 2030?"]
SEMNE = {"ok": "✅", "warn": "⚠️", "error": "❌"}
STARI = {"direct": "✅ confirmată", "derivat": "✅ derivată prin calcul", None: "❌ neconfirmată"}
COLOANE = {"date": "Data", "weekday": "Zi", "conditions": "Condiții", "temp_max_c": "Max °C", "temp_min_c": "Min °C",
           "temp_mean_c": "Medie °C", "precipitation_mm": "Precip. mm", "precip_probability_pct": "Prob. %", "wind_max_kmh": "Vânt km/h"}


# ---------------------------------------------------------------- rularea agentului
def run_agent(events, question, history, llms, failover, verify):
    """Rulează o întrebare și pune în coadă evenimentele, apoi („done”, rezultat, eroare)."""
    async def ask():
        async with open_agent(llms=llms, failover=failover, verify=verify,
                              on_event=lambda *event: events.put(event)) as agent:
            try:
                return await agent.ask(question, history), None
            except Exception as e:  # noqa: BLE001
                return None, e

    # shortcut: loggerul de retry e global, deci două ferestre simultane îl împart; de mutat pe LLM la mai mulți utilizatori
    llm_client.set_logger(lambda msg: events.put(("retry", msg)))
    try:
        events.put(("done", *asyncio.run(ask())))
    except Exception as e:  # noqa: BLE001
        events.put(("done", None, e))


def event_line(places, kind, *args):
    if kind == "tool":
        name, tool_args, res = args
        level, what, detail = describe_tool(name, tool_args, res, places)
        cache = " · ⚡ din cache" if res.get("cached") else ""
        return f"{SEMNE[level]} **{name}** {what} → {detail}{cache}"
    if kind == "failover":
        old, new, err = args
        return f"🔁 {old} a eșuat ({type(err).__name__}); reiau întrebarea cu {new}"
    if kind == "retry":
        return f"🔁 {args[0]}"
    return f"💭 {args[0]}"


def answer_live(turn, history, llms, failover, verify):
    events = queue.Queue()
    threading.Thread(target=run_agent, args=(events, turn["question"], history, llms, failover, verify), daemon=True).start()
    with st.status("Pornesc serverul MCP…", expanded=True) as status:
        while True:
            kind, *args = events.get()
            if kind == "done":
                turn["result"], turn["error"] = args
                return
            if kind == "phase":
                status.update(label=args[0] + "…", expanded=True)
                if args[0].startswith("Rulez"):  # urmează oricum linia cu rezultatul instrumentului
                    continue
            line = event_line(turn["places"], kind, *args)
            turn["steps"].append(line)
            st.markdown(line)


# ---------------------------------------------------------------- tabele și grafice
def chart(rows, title, mark, colors=None):
    """Grafic pe zile din [(dată, serie, valoare)]."""
    df = pd.DataFrame(rows, columns=["Data", "Serie", "Valoare"])
    df["Data"] = pd.to_datetime(df["Data"])
    series = list(df["Serie"].unique())
    color = alt.Color("Serie:N", sort=series, legend=alt.Legend(title=None, orient="top") if len(series) > 1 else None,
                      scale=alt.Scale(domain=series, range=colors) if colors else alt.Scale(domain=series))
    base = alt.Chart(df, title=title, height=260)
    base = base.mark_line(point=alt.OverlayMarkDef(size=60), strokeWidth=2) if mark == "line" else base.mark_bar(
        cornerRadiusEnd=4, width=alt.RelativeBandSize(0.6))
    enc = {
        "x": alt.X("yearmonthdate(Data):O", title=None, axis=alt.Axis(format="%d.%m", labelAngle=0, labelOverlap=True)),
        "y": alt.Y("Valoare:Q", title=None),
        "color": color,
        "tooltip": [alt.Tooltip("Data:T", format="%d.%m.%Y"), "Serie:N", alt.Tooltip("Valoare:Q", format=".1f")],
    }
    if mark == "bar" and len(series) > 1:
        enc["xOffset"] = alt.XOffset("Serie:N", sort=series)
    st.altair_chart(base.encode(**enc), width="stretch")


def show_series(ev):
    daily = ev.get("daily")
    if daily:
        left, right = st.columns(2)
        with left:
            chart([(r["date"], s, r[k]) for s, k in (("Maximă", "temp_max_c"), ("Minimă", "temp_min_c")) for r in daily],
                  "Temperatură (°C)", "line", ["#e76624", "#257de0"])
        with right:
            chart([(r["date"], "Precipitații", r["precipitation_mm"]) for r in daily], "Precipitații (mm)", "bar")
        st.dataframe(pd.DataFrame(daily).rename(columns=COLOANE), hide_index=True)
    else:
        rows = [{"Indicator": INDICATORI.get(k, k), "Min": s["min"], "Max": s["max"], "Medie": s["mean"],
                 "Total": s["total"] if k == "precipitation_mm" else None}
                for k, s in ev["summary"].items() if isinstance(s, dict)]
        st.dataframe(pd.DataFrame(rows), hide_index=True)
        st.caption("Interval lung: se afișează doar rezumatul, calculat în cod.")


def show_comparison(series, names):
    """Toate seriile împreună: rezumat, plus grafice suprapuse dacă acoperă aceleași zile."""
    if all(ev.get("daily") for ev in series) and len({str(ev["period"]) for ev in series}) == 1:
        left, right = st.columns(2)
        for col, key, title, mark in ((left, "temp_max_c", "Temperatura maximă (°C)", "line"),
                                      (right, "precipitation_mm", "Precipitații (mm)", "bar")):
            with col:
                chart([(r["date"], n, r[key]) for ev, n in zip(series, names) for r in ev["daily"]], title, mark)
    st.dataframe(pd.DataFrame([{
        "Loc și interval": f"{n} · {ev['period']['start']} → {ev['period']['end']}",
        "Maximă °C": ev["summary"].get("temp_max_c", {}).get("max"),
        "Minimă °C": ev["summary"].get("temp_min_c", {}).get("min"),
        "Total precip. mm": ev["summary"].get("precipitation_mm", {}).get("total"),
    } for ev, n in zip(series, names)]), hide_index=True)


def show_data(evidence, places):
    series = [ev for ev in unique_series(evidence) if ev.get("period")]
    if not series:
        return
    names = [place_label(places, ev["location"]["latitude"], ev["location"]["longitude"]) for ev in series]
    titles = [f"{n} · {'prognoză' if ev['type'] == 'forecast' else 'istoric'} {ev['period']['start']}"
              for ev, n in zip(series, names)]
    if len(series) == 1:
        st.markdown(f"**{titles[0]} → {series[0]['period']['end']}**")
        show_series(series[0])
    else:
        tabs = st.tabs(["Comparație", *titles])
        with tabs[0]:
            show_comparison(series, names)
        for tab, ev in zip(tabs[1:], series):
            with tab:
                show_series(ev)
    st.caption("Sursa datelor: Open-Meteo. Tabelele și graficele sunt construite în cod, din rezultatele instrumentelor.")


# ---------------------------------------------------------------- rezultat și verificare
def show_verification(res):
    v = res.verification
    if v and not v.get("available"):
        st.warning("Verificarea numerică nu a putut rula.")
    elif v and v["total"]:
        missing = len(v["unconfirmed"])
        label = f"Verificare: {v['confirmed']}/{v['total']} valori confirmate" + (f", {missing} neconfirmate" if missing else "")
        with st.expander(label, expanded=bool(missing), icon="⚠️" if missing else "✅"):
            st.dataframe(pd.DataFrame([{"Stare": STARI[c["status"]], "Valoare": f"{c['value']} {c['unit']}".strip(),
                                        "Fragment din răspuns": c["text"]} for c in v["claims"]]), hide_index=True)
    elif v:
        st.caption("Verificare: răspunsul nu conține valori numerice.")
    if res.weekday_warning:
        st.warning(res.weekday_warning)


def show_turn(turn):
    with st.chat_message("user"):
        st.markdown(turn["question"])
    with st.chat_message("assistant"):
        res, err = turn["result"], turn["error"]
        if err is not None:
            st.error(f"**Întrebarea nu a putut fi procesată.** {error_hint(err).replace('cu /provider', 'din bara laterală')}")
            with st.expander("Detalii tehnice"):
                st.code(f"{type(err).__name__}: {err}", language=None, wrap_lines=True)
        elif res is None:
            st.warning("Întrebarea a fost întreruptă. Trimite-o din nou.")
        elif res.hit_limit:
            st.warning(res.raw_answer)
        else:
            st.markdown(res.raw_answer or "(fără răspuns)")
        if res is not None:
            show_verification(res)
            show_data(res.evidence, turn["places"])
            cacheable = [ev["cached"] for ev in res.evidence if "cached" in ev]
            st.caption(" · ".join(filter(None, [
                "🔁 rezervă" if res.failovers else "", res.provider, res.model, f"{res.steps} {'pas' if res.steps == 1 else 'pași'}", f"{res.elapsed:.0f} s",
                f"⚡ cache: {sum(cacheable)}/{len(cacheable)} apeluri" if cacheable else ""])))
        if turn["steps"]:
            with st.expander(f"Pașii agentului ({len(turn['steps'])})"):
                for line in turn["steps"]:
                    st.markdown(line)


# ---------------------------------------------------------------- pagina
def sidebar():
    """Returnează (llms, failover, verify); `llms` e gol dacă niciun furnizor nu funcționează."""
    with st.sidebar:
        st.header("Setări")
        if st.button("Reverifică furnizorii", width="stretch") or "providers" not in st.session_state:
            with st.spinner("Verific furnizorii…"):
                st.session_state.providers = llm_client.check_all()
        statuses = {s["name"]: s for s in st.session_state.providers}
        working = [s["llm"] for s in statuses.values() if s["ok"]]
        options = ["auto", *statuses]
        default = os.getenv("PROVIDER", "auto").strip().lower()
        choice = st.selectbox("Furnizor de model", options, index=options.index(default) if default in options else 0,
                              format_func=lambda n: "automat (cu rezervă)" if n == "auto" else
                              f"{n} · {'local' if statuses[n]['local'] else 'cloud'}")
        for name, s in statuses.items():
            st.caption(f"✅ {name}: {s['model']}" if s["ok"] else f"❌ {name}: {s['reason']}")
        verify = st.toggle("Verificare numerică", value=os.getenv("VERIFY", "1") == "1")
        if st.button("Conversație nouă", width="stretch"):
            st.session_state.turns = []
        st.caption(f"Țară implicită: {os.getenv('DEFAULT_COUNTRY', 'RO')} · MAX_STEPS: {llm_client.env_int('MAX_STEPS', 10, minimum=1)}")
    if choice == "auto":
        return working, len(working) > 1, verify
    return ([statuses[choice]["llm"]] if statuses[choice]["ok"] else []), False, verify


def main():
    st.set_page_config(page_title="Meteo Agent", page_icon="🌦️", layout="centered")
    st.session_state.setdefault("turns", [])
    st.title("🌦️ Meteo Agent")
    st.caption("Întrebări despre vreme în limba română · date Open-Meteo prin server MCP propriu · valori verificate în cod")
    llms, failover, verify = sidebar()

    turns = st.session_state.turns
    for turn in turns:
        show_turn(turn)
    if not llms:
        st.error("Furnizorul ales nu este disponibil. Vezi motivul în bara laterală, apoi apasă „Reverifică furnizorii”.")

    question = st.chat_input("Scrie o întrebare despre vreme", disabled=not llms) or st.session_state.pop("example", None)
    examples = st.empty()  # golit imediat ce începe o întrebare
    if not turns and not question:
        with examples.container():
            st.markdown("**Exemple de întrebări**")
            for i, example in enumerate(EXEMPLE_GUI):
                st.button(example, key=f"exemplu{i}", disabled=not llms, width="stretch",
                          on_click=st.session_state.update, kwargs={"example": example})
    if not question:
        return

    history = [m for t in turns if t["result"] for m in ({"role": "user", "content": t["question"]},
                                                        {"role": "assistant", "content": t["result"].raw_answer})]
    turn = {"question": question, "steps": [], "places": [], "result": None, "error": None}
    turns.append(turn)
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        answer_live(turn, history[-12:], llms, failover, verify)
    st.rerun()


main()
