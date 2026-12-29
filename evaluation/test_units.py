"""Teste unitare offline (fără rețea, fără model):  ./meteo test"""
import asyncio
import json
import os
import sys
import tempfile
import time
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "mcp_server"))

from cache import TTLCache  # noqa: E402
from stats import summarize_series  # noqa: E402
import weather_api  # noqa: E402
import httpx  # noqa: E402
import openai  # noqa: E402
from types import SimpleNamespace as NS  # noqa: E402

from agent import llm_client  # noqa: E402
from agent.core import Agent, assistant_message, calendar_extra, for_model, source_line  # noqa: E402
from agent.verifier import check_claim, check_weekdays, collect_numbers  # noqa: E402


def test_stats():
    s = summarize_series([1, 2, 3, None, 4.5])
    assert s["count"] == 4 and s["ignored"] == 1
    assert s["min"] == 1 and s["max"] == 4.5 and s["total"] == 10.5 and s["mean"] == 2.62
    assert summarize_series([])["ok"] is False


def test_cache_ttl():
    with tempfile.TemporaryDirectory() as d:
        c = TTLCache(os.path.join(d, "c.sqlite"))
        c.set("k", {"a": 1}, ttl=1)
        assert c.get("k") == {"a": 1}
        time.sleep(1.2)
        assert c.get("k") is None
        c.close()  # pe Windows fișierul deschis nu poate fi șters


def test_cache_defect_nu_opreste_instrumentele():
    with tempfile.TemporaryDirectory() as d:
        c = TTLCache(d)  # un director în loc de fișier: SQLite nu-l poate deschide
        assert not c.enabled and c.get("k") is None
        c.set("k", 1, ttl=10)  # nu aruncă excepție


def test_validari_date():
    assert weather_api.get_history(47.6, 26.2, "2099-12-01", "2099-12-31")["error_type"] == "no_data"
    assert weather_api.get_history(47.6, 26.2, "1900-07-01", "1900-07-31")["error_type"] == "no_data"
    assert weather_api.get_history(47.6, 26.2, "2025-13-01", "2025-12-31")["error_type"] == "invalid_input"
    assert weather_api.get_forecast(47.6, 26.2, 20)["error_type"] == "invalid_input"
    assert weather_api.get_forecast(200, 26.2, 3)["error_type"] == "invalid_input"
    assert weather_api.get_forecast(47.6, 26.2, 2.5)["error_type"] == "invalid_input"
    assert weather_api.get_forecast("abc", 26.2, 3)["error_type"] == "invalid_input"
    assert summarize_series(None)["error_type"] == "invalid_input"


def test_verificator_numeric():
    evidence = [{"daily": [{"temp_max_c": 12.4, "precipitation_mm": 3.0}, {"temp_max_c": 8.1, "precipitation_mm": 0.0}]}]
    pool = []
    collect_numbers(evidence, pool)
    assert check_claim("12.4", pool) == "direct"
    assert check_claim("12", pool) == "direct"        # rotunjit
    assert check_claim("4.3", pool) is None            # fără comparație nu se derivă
    assert check_claim("4.3", pool, [8.1, 12.4]) == "derivat"
    assert check_claim("25.7", pool) is None           # inventat
    assert check_claim("abc", pool) is None
    pool2 = []
    collect_numbers([{"location": {"latitude": 47.63, "population": 92000}, "daily": [{"temp_max_c": 3.1}]}], pool2)
    assert pool2 == [3.1]                              # coordonatele nu „confirmă” valori


def test_verificator_unitate_lipita_de_valoare():
    assert check_claim("0%", [0.0]) == check_claim("12.4 °C", [12.4]) == check_claim("-3,5 mm", [-3.5]) == "direct"
    assert check_claim("12.4 °C", [13.0]) is None and check_claim("%", [0.0]) is None
    assert check_claim("10-15 °C", [10.0, 15.0]) is None  # un interval nu e o singură valoare


def test_sursa_si_interval():
    ev = [{"ok": True, "type": "forecast", "period": {"start": "2026-12-26", "end": "2026-12-28"}}]
    assert source_line(ev) == "Date: Open-Meteo; interval: 2026-12-26 → 2026-12-28."
    assert source_line([{"ok": False}]) == ""
    geo = {"ok": True, "status": "unique", "location": {"name": "Suceava", "country": "România", "latitude": 47.63, "longitude": 26.25}}
    ev[0]["location"] = {"latitude": 47.625, "longitude": 26.25}
    assert "loc: Suceava, România;" in source_line([geo] + ev)


def test_zile_saptamana():
    assert check_weekdays("joi, 26 noiembrie 2026 e frig") == ""
    bad = check_weekdays("**Sambata, 26 noiembrie 2026:** ninsoare")  # 26.11.2026 e joi
    assert "joi" in bad and "26" in bad
    assert weather_api._weekday_ro("2026-11-28") == "sâmbătă"
    # fără an, în decembrie: „vineri, 1 ianuarie” se referă la anul următor (2027-01-01 e vineri)
    assert check_weekdays("vineri, 1 ianuarie", today=date(2026, 12, 20)) == ""
    assert "vineri" in check_weekdays("joi, 1 ianuarie", today=date(2026, 12, 20))
    cal = calendar_extra(date(2026, 11, 26))
    assert "sâmbătă 2026-11-28 -> zile=3" in cal and "marți 2026-12-01 -> zile=6" in cal


def test_geocodare_tara_implicita():
    suceava = {"name": "Suceava", "admin1": "Suceava", "country": "România", "country_code": "RO",
               "latitude": 47.63, "longitude": 26.25, "population": 92000}
    suceveni = {"name": "Suceveni", "admin1": "Cernăuți", "country": "Ucraina", "country_code": "UA",
                "latitude": 48.05, "longitude": 25.84, "population": 1200}
    paris = {"name": "Paris", "admin1": "Île-de-France", "country": "Franța", "country_code": "FR",
             "latitude": 48.85, "longitude": 2.35, "population": 2_100_000}
    sf1 = {"name": "Springfield", "admin1": "Illinois", "country": "SUA", "country_code": "US",
           "latitude": 39.8, "longitude": -89.6, "population": 114000}
    sf2 = {"name": "Springfield", "admin1": "Missouri", "country": "SUA", "country_code": "US",
           "latitude": 37.2, "longitude": -93.3, "population": 169000}

    with mock.patch.object(weather_api, "DEFAULT_COUNTRY", "RO"):
        with mock.patch.object(weather_api, "_search_places") as sp:
            def search(oras, country=None):
                if oras == "Suceava":
                    return [suceava], False
                if country == "RO":
                    return [], False
                return {"Sucheveny": [suceveni], "Paris": [paris], "Springfield": [sf1, sf2], "Zorgon": []}[oras], False
            sp.side_effect = search
            assert weather_api.geocode("Suceava")["status"] == "unique"
            assert weather_api.geocode("Sucheveny")["status"] == "confirm"        # doar în Ucraina, loc mic
            assert weather_api.geocode("Paris")["status"] == "unique"              # oraș mare: fără confirmare
            assert weather_api.geocode("Springfield")["status"] == "ambiguous"
            assert weather_api.geocode("Zorgon")["error_type"] == "not_found"
            assert weather_api.geocode("Sucheveny", tara="UA")["status"] == "unique"  # după confirmare


def test_coordonate_doar_din_geocode():
    place = {"name": "Suceava", "latitude": 47.6345, "longitude": 26.2543, "population": 92000}
    twins = [{"name": "Springfield", "latitude": 39.8, "longitude": -89.6, "population": 114000},
             {"name": "Springfield", "latitude": 37.2, "longitude": -93.3, "population": 169000}]
    daily = {"time": []}
    with mock.patch.object(weather_api, "_geocoded", set()), \
            mock.patch.object(weather_api, "_search_places") as search, \
            mock.patch.object(weather_api, "_cached_get", return_value=({"daily": daily}, False)) as api:
        def forecast(lat, lon):
            return weather_api.get_forecast(lat, lon, 3)

        def history(lat, lon):
            return weather_api.get_history(lat, lon, "2025-01-01", "2025-01-02")

        for tool in (forecast, history):                       # înainte de geocode: eroare ca date, fără cerere la API
            assert tool(47.6345, 26.2543)["error_type"] == "not_geocoded"
        api.assert_not_called()
        search.return_value = ([], False)
        assert weather_api.geocode("Zorgon")["error_type"] == "not_found"
        assert forecast(47.6345, 26.2543)["error_type"] == "not_geocoded"
        search.return_value = ([place], False)
        weather_api.geocode("Suceava")
        for tool in (forecast, history):
            assert tool(47.6345, 26.2543)["ok"] and tool(47.63, 26.25)["ok"]  # exact sau rotunjit la 2 zecimale
            assert tool(47.70, 26.25)["error_type"] == "not_geocoded"         # alt loc, la ~7 km
            assert tool(47.63, 26.35)["error_type"] == "not_geocoded"
        search.return_value = (twins, False)
        assert weather_api.geocode("Springfield")["status"] == "ambiguous"
        assert forecast(39.8, -89.6)["ok"]                     # candidat ales de utilizator după precizare


# ---------------------------------------------------------------- agent, retry, furnizori (cu model simulat)
def _msg(content=None, calls=()):
    tcs = [NS(id=f"c{i}", function=NS(name=n, arguments=a),
              model_dump=lambda exclude_none=True, n=n, a=a, i=i: {"id": f"c{i}", "function": {"name": n, "arguments": a}})
           for i, (n, a) in enumerate(calls)]
    return NS(content=content, tool_calls=tcs or None)


class FakeLLM:
    def __init__(self, name, replies):
        self.name, self.model, self.replies, self.calls = name, "fake", list(replies), 0

    def chat(self, messages, tools=None):
        self.calls += 1
        r = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(r, Exception):
            raise r
        return r


class FakeSession:
    async def call_tool(self, name, args):
        if name == "boom":
            raise RuntimeError("serverul a căzut")
        text = json.dumps({"ok": True, "echo": args})
        return NS(isError=False, content=[NS(type="text", text=text)])


def _agent(llms, max_steps=3, failover=False):
    return Agent(llms, FakeSession(), tools=[], max_steps=max_steps, verify=False, failover=failover)


def test_agent_max_steps():
    llm = FakeLLM("a", [_msg(calls=[("geocode", '{"oras":"X"}')])])  # cere mereu instrumente
    res = asyncio.run(_agent([llm], max_steps=3).ask("q"))
    assert res.hit_limit and res.steps == 3 and llm.calls == 3 and len(res.tool_calls) == 3


def test_agent_erori_instrument_ca_date():
    llm = FakeLLM("a", [_msg(calls=[("boom", "{}"), ("geocode", "{nu e json")]), _msg("Nu pot răspunde cu aceste date.")])
    res = asyncio.run(_agent([llm]).ask("q"))
    assert not res.hit_limit and res.steps == 2
    assert res.evidence[0]["ok"] is False and "RuntimeError" in res.evidence[0]["error"]
    assert res.evidence[1]["error_type"] == "invalid_input"


def test_agent_reaminteste_instrumentele_o_data():
    llm = FakeLLM("a", [_msg("Mâine plouă 12 mm."), _msg(calls=[("geocode", "{}")]), _msg("Gata.")])
    res = asyncio.run(_agent([llm], max_steps=5).ask("q"))
    assert res.raw_answer == "Gata." and res.tool_calls and res.steps == 3


def test_agent_reia_dupa_coordonate_respinse():
    class Session(FakeSession):
        async def call_tool(self, name, args):
            ok = name == "geocode"
            text = json.dumps({"ok": ok} if ok else {"ok": False, "error_type": "not_geocoded", "error": "x"})
            return NS(isError=False, content=[NS(type="text", text=text)])

    llm = FakeLLM("a", [_msg(calls=[("get_history", "{}")]), _msg("Dă-mi coordonatele."),
                        _msg(calls=[("geocode", "{}")]), _msg("Gata.")])
    agent = _agent([llm], max_steps=6)
    agent.session = Session()
    res = asyncio.run(agent.ask("q"))
    assert res.raw_answer == "Gata." and [n for n, _ in res.tool_calls] == ["get_history", "geocode"]
    llm = FakeLLM("a", [_msg(calls=[("get_history", "{}")]), _msg("Renunț.")])  # reamintirea vine o singură dată
    agent.set_llms([llm], False)
    res = asyncio.run(agent.ask("q"))
    assert res.raw_answer == "Renunț." and res.steps == 3


def test_agent_failover_reia_intrebarea():
    bad = FakeLLM("cloud", [RuntimeError("quota")])
    good = FakeLLM("local", [_msg(calls=[("geocode", "{}")]), _msg("Răspuns local.")])
    events = []
    agent = _agent([bad, good], failover=True)
    agent.on_event = lambda kind, *a: events.append(kind)
    res = asyncio.run(agent.ask("q"))
    assert res.provider == "local" and res.raw_answer == "Răspuns local." and res.failovers[0][:2] == ("cloud", "local")
    assert "failover" in events


def test_gemini_thought_signature_pastrat():
    tc = NS(id="x", function=NS(name="geocode", arguments='{"oras":"Iasi"}'),
            model_dump=lambda exclude_none=True: {"id": "x", "extra_content": {"google": {"thought_signature": "SIG"}}})
    m = assistant_message(NS(content=None, tool_calls=[tc]), 1)
    assert m["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "SIG" and m["content"] == ""


def test_rezultat_compactat_pentru_context_mic():
    big = {"ok": True, "daily": [{"temp_max_c": i} for i in range(500)], "summary": {"temp_max_c": {"max": 499}}}
    slim = json.loads(for_model(big, 2000))
    assert "daily" not in slim and slim["summary"]["temp_max_c"]["max"] == 499 and "omise" in slim["note"]
    full = json.loads(for_model(big, 0))  # 0 = fără limită, dar în format tabelar
    assert full["daily"]["columns"] == ["temp_max_c"] and full["daily"]["rows"][499] == [499]


def test_retry_backoff_cu_jitter():
    os.environ.update(LLM_MAX_RETRIES="3", LLM_BACKOFF_BASE="1", LLM_BACKOFF_MAX="30")
    llm = llm_client.LLM("ollama")
    req = httpx.Request("POST", "http://x")
    transient = openai.RateLimitError("429", response=httpx.Response(429, request=req), body=None)
    ok = NS(choices=[NS(message="raspuns")])
    seq = [transient, transient, ok]
    llm.client = NS(chat=NS(completions=NS(create=lambda **kw: (lambda r: (_ for _ in ()).throw(r) if isinstance(r, Exception) else r)(seq.pop(0)))))
    sleeps = []
    with mock.patch.object(llm_client.time, "sleep", sleeps.append):
        assert llm.chat([{"role": "user", "content": "x"}]) == "raspuns"
    assert len(sleeps) == 2 and 0.5 <= sleeps[0] <= 1.0 and 1.0 <= sleeps[1] <= 2.0  # exponențial + jitter

    # cotă epuizată (serverul cere o oră): fără reîncercări, eroarea urcă imediat pentru failover
    quota = openai.RateLimitError("quota", response=httpx.Response(429, request=req, headers={"retry-after": "3600"}), body=None)
    seq[:] = [quota]
    sleeps.clear()
    with mock.patch.object(llm_client.time, "sleep", sleeps.append):
        try:
            llm.chat([{"role": "user", "content": "x"}])
            raise AssertionError("trebuia să arunce RateLimitError")
        except openai.RateLimitError:
            pass
    assert sleeps == []


def test_interfata_grafica():
    """Rulează pagina Streamlit cu un model și un agent simulate: răspuns, tabel, verificare, cache, erori."""
    import logging
    from contextlib import asynccontextmanager
    from streamlit.testing.v1 import AppTest
    from agent import core
    logging.getLogger("streamlit").setLevel(logging.ERROR)

    day = {"date": "2026-12-26", "weekday": "sâmbătă", "conditions": "senin", "temp_max_c": 5.0, "temp_min_c": -1.0,
           "precipitation_mm": 0.0, "precip_probability_pct": 3, "wind_max_kmh": 9.0}
    forecast = {"ok": True, "type": "forecast", "location": {"latitude": 47.63, "longitude": 26.25}, "daily": [day],
                "period": {"start": "2026-12-26", "end": "2026-12-26"}, "summary": {}, "cached": True}
    claims = [{"text": "maximă 5 °C", "value": "5", "unit": "°C", "status": "direct"},
              {"text": "vânt 40 km/h", "value": "40", "unit": "km/h", "status": None}]
    check = {"available": True, "total": 2, "confirmed": 1, "unconfirmed": claims[1:], "claims": claims}
    replies = [core.AgentResult("", "Va fi senin.", 2, evidence=[forecast], verification=check, provider="fake"),
               RuntimeError("503 high demand")]
    seen = []

    @asynccontextmanager
    async def fake_open_agent(on_event=None, **_):
        async def ask(question, history):
            seen.append(history)
            on_event("tool", "get_forecast", {}, forecast)
            r = replies.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        yield NS(ask=ask)

    status = {"name": "ollama", "llm": FakeLLM("ollama", []), "ok": True, "reason": "ok", "model": "fake", "local": True}
    script = str(Path(core.ROOT) / "agent" / "gui.py")
    with mock.patch.object(core, "open_agent", fake_open_agent), mock.patch.dict(os.environ, {"PROVIDER": "auto"}), \
            mock.patch.object(llm_client, "check_all", return_value=[status]):
        at = AppTest.from_file(script, default_timeout=30).run()
        at.button(key="exemplu0").click().run()
        assert not at.exception and "Va fi senin." in [m.value for m in at.markdown]
        assert any("1/2 valori confirmate, 1 neconfirmate" in e.label for e in at.expander)
        assert any("cache: 1/1" in c.value for c in at.caption)
        assert any("Max °C" in d.value.columns for d in at.dataframe)
        at.chat_input[0].set_value("Și duminică?").run()
        assert [m["content"] for m in seen[1]][1] == "Va fi senin."       # istoricul ajunge la agent
        assert not at.exception and "supraîncărcat" in at.error[0].value  # eroare explicată, fără traceback
        status["ok"] = False
        at = AppTest.from_file(script, default_timeout=30).run()
        assert at.error and at.chat_input[0].disabled and any("Reverifică" in b.label for b in at.button)


def test_env_int_robust():
    with mock.patch.dict(os.environ, {"MAX_STEPS": "abc"}):
        assert llm_client.env_int("MAX_STEPS", 10, minimum=1) == 10
    with mock.patch.dict(os.environ, {"MAX_STEPS": "0"}):
        assert llm_client.env_int("MAX_STEPS", 10, minimum=1) == 1


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"OK    {name}")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"EȘEC  {name}: {type(e).__name__}: {e}")
    print("Toate testele au trecut." if not failed else f"{failed} teste au eșuat.")
    sys.exit(1 if failed else 0)
