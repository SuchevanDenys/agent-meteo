"""Conector OpenAI-compatibil pentru Gemini / Mistral / Ollama / LM Studio.

- toți furnizorii folosesc același client `openai`; diferă doar `base_url`, cheia și modelul;
- erorile temporare (429, 5xx, timeout, conexiune) se reîncearcă cu backoff exponențial + jitter;
  o cotă epuizată (429 cu așteptare lungă) NU se reîncearcă: eroarea urcă imediat, ca agentul
  să poată trece pe furnizorul de rezervă;
- `check_all()` verifică în paralel ce furnizori sunt utilizabili chiar acum.
"""
from __future__ import annotations

import json
import os
import random
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from openai import (
    APIConnectionError,
    APITimeoutError,
    InternalServerError,
    OpenAI,
    RateLimitError,
)

TRANSIENT_ERRORS = (RateLimitError, APIConnectionError, APITimeoutError, InternalServerError)


def env_int(name: str, default: int, minimum: int = 0) -> int:
    """Citește un întreg din mediu; valorile lipsă sau invalide revin la `default`, apoi se aplică `minimum`."""
    try:
        value = int(str(os.getenv(name, default)).strip())
    except ValueError:
        value = default
    return max(minimum, value)


def env_float(name: str, default: float, minimum: float = 0.0) -> float:
    try:
        value = float(str(os.getenv(name, default)).strip())
    except ValueError:
        value = default
    return max(minimum, value)


# Configurația fiecărui furnizor. `local=True` înseamnă că rulează pe calculatorul tău.
PROVIDERS: dict[str, dict] = {
    "gemini": {
        "base_url": lambda: os.getenv("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
        "key_env": "GEMINI_API_KEY",
        "model_env": "GEMINI_MODEL",
        "default_model": "gemini-3.5-flash-lite",
        "local": False,
    },
    "mistral": {
        "base_url": lambda: os.getenv("MISTRAL_BASE_URL", "https://api.mistral.ai/v1"),
        "key_env": "MISTRAL_API_KEY",
        "model_env": "MISTRAL_MODEL",
        "default_model": "mistral-small-latest",
        "local": False,
    },
    "ollama": {
        "base_url": lambda: os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
        "key_env": None,
        "model_env": "OLLAMA_MODEL",
        "default_model": "qwen3.5:4b",
        "local": True,
    },
    "lmstudio": {
        "base_url": lambda: os.getenv("LMSTUDIO_BASE_URL", "http://localhost:1234/v1"),
        "key_env": None,
        "model_env": "LMSTUDIO_MODEL",
        "default_model": "",  # gol = primul model încărcat în LM Studio
        "local": True,
    },
}

PLACEHOLDER_KEYS = {"", "your-key-here", "changeme", "none"}

# Funcția folosită pentru mesaje (retry etc.). Interfața o înlocuiește cu una care scrie frumos în terminal.
_logger: Callable[[str], None] = lambda msg: print(msg, file=sys.stderr)  # noqa: E731


def set_logger(fn: Callable[[str], None]) -> None:
    global _logger
    _logger = fn


def server_retry_after(err: Exception) -> float | None:
    """Câte secunde cere serverul să așteptăm: header-ul `Retry-After` sau `retryDelay` din corpul erorii Gemini."""
    response = getattr(err, "response", None)
    header = response.headers.get("retry-after") if response is not None else None
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    body = json.dumps(getattr(err, "body", None) or "", default=str)
    m = re.search(r'retryDelay"?\s*:\s*"(\d+(?:\.\d+)?)s', body)
    return float(m.group(1)) if m else None


def backoff_delay(attempt: int, base: float, cap: float) -> float:
    """Backoff exponențial cu „equal jitter”: jumătate fix, jumătate aleator, plafonat la `cap`.
    attempt=1 -> ~[base/2, base], attempt=2 -> ~[base, 2*base], ..."""
    d = min(cap, base * 2 ** (attempt - 1))
    return d / 2 + random.uniform(0, d / 2)


class LLM:
    """Un furnizor de model, cu verificare de disponibilitate și apel de chat cu retry."""

    def __init__(self, name: str):
        cfg = PROVIDERS[name]
        self.name = name
        self.cfg = cfg
        self.local: bool = cfg["local"]
        key = os.getenv(cfg["key_env"], "").strip() if cfg["key_env"] else "local"
        self.api_key = "" if key.lower() in PLACEHOLDER_KEYS else key
        self.model: str = os.getenv(cfg["model_env"], "").strip() or cfg["default_model"]
        self.base_url: str = cfg["base_url"]()
        self.max_retries = env_int("LLM_MAX_RETRIES", 4, minimum=0)      # reîncercări după prima încercare
        self.backoff_base = env_float("LLM_BACKOFF_BASE", 1.0, minimum=0.0)
        self.backoff_max = env_float("LLM_BACKOFF_MAX", 30.0, minimum=0.0)
        self.note = ""  # avertisment non-fatal (ex. modelul nu apare în listă)
        self.client = OpenAI(
            base_url=self.base_url,
            api_key=self.api_key or "none",
            max_retries=0,  # retry-ul îl facem noi, explicit, ca să-l putem afișa
            timeout=env_float("LLM_TIMEOUT", 120.0, minimum=1.0),
        )

    def __repr__(self) -> str:
        return f"LLM({self.name}, {self.model})"

    def check(self) -> tuple[bool, str]:
        """Returnează (ok, motiv). Verifică cheia, că serverul răspunde și că modelul există."""
        if not self.local and not self.api_key:
            return False, f"lipsește {self.cfg['key_env']} din .env"
        try:
            ids = [m.id for m in self.client.with_options(timeout=6).models.list()]
        except Exception as e:  # noqa: BLE001
            if self.local:
                return False, f"serverul nu rulează la {self.base_url} (pornește aplicația)"
            return False, f"indisponibil ({type(e).__name__}); verifică cheia și conexiunea"
        short = [i.split("/")[-1] for i in ids]
        if self.name == "ollama":
            if self.model not in short and f"{self.model}:latest" not in short:
                return False, f"modelul {self.model} nu e descărcat (rulează: ollama pull {self.model})"
        elif self.name == "lmstudio":
            if not short:
                return False, "niciun model încărcat în LM Studio"
            if not self.model:
                self.model = short[0]
            elif self.model not in short:
                return False, f"modelul {self.model} nu e încărcat; disponibile: {', '.join(short[:4])}"
        elif short and self.model not in short:
            sugestii = [i for i in short if "flash" in i or "small" in i][:4]
            return False, f"modelul {self.model} nu există; variante: {', '.join(sugestii) or '—'}"
        return True, "ok"

    def _request_kwargs(self, messages: list[dict], tools: list[dict] | None) -> dict:
        kwargs: dict = {"model": self.model, "messages": messages}
        if self.name != "gemini":  # modelele Gemini noi ignoră/resping `temperature`
            kwargs["temperature"] = 0
        if tools:
            kwargs["tools"] = tools
        if self.name == "ollama":
            # Modelele cu „thinking” (qwen3.x) gândesc implicit: de ~50x mai lent la răspunsuri scurte.
            # OLLAMA_REASONING: none (implicit) | low | medium | high; gol = setarea modelului.
            effort = os.getenv("OLLAMA_REASONING", "none").strip()
            if effort:
                kwargs["reasoning_effort"] = effort
        return kwargs

    def chat(self, messages: list[dict], tools: list[dict] | None = None):
        """Apel chat cu retry (backoff exponențial + jitter) la erori temporare. Returnează mesajul modelului."""
        kwargs = self._request_kwargs(messages, tools)
        for attempt in range(1, self.max_retries + 2):
            try:
                return self.client.chat.completions.create(**kwargs).choices[0].message
            except TRANSIENT_ERRORS as e:
                hinted = server_retry_after(e)
                if isinstance(e, RateLimitError) and hinted is not None and hinted > self.backoff_max:
                    raise  # cotă epuizată: nu are rost să așteptăm minute/ore; agentul trece pe rezervă
                if attempt > self.max_retries:
                    raise
                wait = max(backoff_delay(attempt, self.backoff_base, self.backoff_max), hinted or 0.0)
                _logger(f"{self.name}: {type(e).__name__}, reîncerc în {wait:.1f}s ({attempt}/{self.max_retries})")
                time.sleep(wait)
        raise RuntimeError("unreachable")  # pragma: no cover


def provider_order() -> list[str]:
    configured = [p.strip() for p in os.getenv("PROVIDER_ORDER", "gemini,mistral,ollama,lmstudio").split(",") if p.strip()]
    order = [p for p in configured if p in PROVIDERS]
    return order + [p for p in PROVIDERS if p not in order]


def check_all() -> list[dict]:
    """Verifică toți furnizorii în paralel. Returnează o listă de dicționare (în ordinea din PROVIDER_ORDER)."""
    llms = [LLM(n) for n in provider_order()]

    def run(llm: LLM) -> dict:
        ok, reason = llm.check()
        return {"name": llm.name, "llm": llm, "ok": ok, "reason": reason, "model": llm.model, "local": llm.local}

    with ThreadPoolExecutor(max_workers=len(llms)) as pool:
        return list(pool.map(run, llms))


def select_providers(requested: str = "auto") -> list[LLM]:
    """Lista de furnizori funcționali. `auto` -> toți cei funcționali (primul e principal, restul rezervă)."""
    requested = (requested or "auto").strip().lower()
    if requested != "auto":
        if requested not in PROVIDERS:
            raise RuntimeError(f"Furnizor necunoscut: '{requested}'. Alege din: {', '.join(PROVIDERS)} sau auto.")
        llm = LLM(requested)
        ok, reason = llm.check()
        if not ok:
            raise RuntimeError(f"{requested}: {reason}")
        return [llm]
    working = [s["llm"] for s in check_all() if s["ok"]]
    if not working:
        raise RuntimeError("Niciun furnizor funcțional. Rulează doctorul (./meteo doctor) ca să vezi ce lipsește.")
    return working
