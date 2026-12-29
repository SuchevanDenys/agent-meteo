"""Server MCP pentru analiză meteo (Open-Meteo). Rulare: python mcp_server/server.py (stdio)."""
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from mcp.server.fastmcp import FastMCP  # noqa: E402

import stats  # noqa: E402
import weather_api  # noqa: E402

logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
for _noisy in ("httpx", "httpcore", "mcp"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

mcp = FastMCP("meteo", log_level="WARNING")


@mcp.tool()
def geocode(oras: str, tara: str | None = None) -> dict:
    """Găsește coordonatele unui oraș. `tara` e opțional (cod ISO din 2 litere, ex. RO).
    Statusuri: 'unique' (cu location), 'ambiguous' (cu candidates), 'confirm' (loc doar în altă țară: cere confirmare)
    sau eroare 'not_found'. Implicit caută în țara implicită (România)."""
    return weather_api.geocode(oras, tara)


@mcp.tool()
def get_forecast(lat: float, lon: float, zile: int) -> dict:
    """Prognoza meteo zilnică pentru următoarele `zile` zile (1-16): temperaturi, precipitații,
    probabilitate de ploaie, vânt. Include și un `summary` calculat în cod.
    `lat` și `lon` trebuie să vină din rezultatul `geocode`; altfel întoarce eroarea 'not_geocoded'."""
    return weather_api.get_forecast(lat, lon, zile)


@mcp.tool()
def get_history(lat: float, lon: float, data_start: str, data_end: str) -> dict:
    """Date meteo istorice zilnice (de la 1940-01-01 până în urmă cu câteva zile).
    Datele sunt în format YYYY-MM-DD, interval maxim 366 zile. Include `summary` calculat în cod.
    `lat` și `lon` trebuie să vină din rezultatul `geocode`; altfel întoarce eroarea 'not_geocoded'."""
    return weather_api.get_history(lat, lon, data_start, data_end)


@mcp.tool()
def summarize_series(valori: list[float | None]) -> dict:
    """Statistici (count, min, max, mean, total) pentru o listă de valori numerice.
    Calculate în cod; valorile None sunt ignorate."""
    return stats.summarize_series(valori)


if __name__ == "__main__":
    mcp.run()
