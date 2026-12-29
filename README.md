# Meteo Agent – analiză meteo asistată de un sistem inteligent

Agent în Python (linie de comandă și interfață grafică) care răspunde în limba română la întrebări meteo („Unde e mai bine să fac o drumeție sâmbătă:
Suceava, Brașov sau Cluj?”). Modelul de limbaj alege singur instrumentele unui **server MCP propriu** (date Open-Meteo,
fără cheie API). Tabelele zilnice sunt generate de cod, iar un **verificator** confirmă în cod valorile numerice și
zilele săptămânii din răspuns.

- **4 furnizori de model**, toți prin același conector OpenAI-compatibil: Gemini și Mistral (cloud), Ollama și
  LM Studio (local); selectați din `.env`, din linia de comandă sau din meniu, cu **failover** automat.
- **Server MCP** (stdio) cu 4 instrumente: `geocode`, `get_forecast`, `get_history`, `summarize_series`;
  testat separat cu MCP Inspector.
- **Robustețe**: `MAX_STEPS`, erorile instrumentelor returnate modelului ca date JSON, retry cu backoff exponențial
  și jitter, cache SQLite cu TTL.
- **Interfață grafică** locală (Streamlit): chat, pașii agentului în timp real, tabele, grafice și panou de verificare.
- **Evaluare proprie**: 12 cazuri cu rezultat așteptat + 20 de teste offline.

---

## 1. Instalare

Cerințe: **Python 3.10+**, opțional **Node.js 18+** (doar pentru MCP Inspector) și **Ollama** (pentru modelul local).

**Varianta rapidă: lansatorul face totul la prima rulare** (mediu virtual, dependențe, `.env`):

```bash
./meteo doctor          # macOS / Linux
```
```powershell
.\meteo.cmd doctor      # Windows
```

**Varianta manuală** (echivalentă):

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
```

Apoi completează în `.env` cel puțin o cheie cloud și/sau pornește un model local:

| Furnizor | Ce trebuie | Variabile |
|---|---|---|
| Gemini (cloud) | cheie gratuită de la https://aistudio.google.com/apikey | `GEMINI_API_KEY`, `GEMINI_MODEL` |
| Mistral (cloud) | cheie de la https://console.mistral.ai (plan activ) | `MISTRAL_API_KEY`, `MISTRAL_MODEL` |
| Ollama (local) | `ollama pull qwen2.5:7b`, aplicația Ollama pornită | `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_REASONING` |
| LM Studio (local) | un model încărcat, *Developer → Start Server* | `LMSTUDIO_BASE_URL` (port configurabil), `LMSTUDIO_MODEL` |

`./meteo doctor` arată ce furnizori funcționează, starea serverului MCP, a cache-ului, contextul modelului Ollama
și dacă `.env.example` conține din greșeală chei reale.

> **Ollama, context:** Ollama pornește modelele cu un context de 4096 de tokeni. Agentul trimite rezultatele
> compactat ca să încapă, dar pentru întrebări cu mai multe orașe se recomandă un context mai mare: setează
> variabila de sistem `OLLAMA_CONTEXT_LENGTH=16384` (sau din Settings în aplicația Ollama) și repornește Ollama.

## 2. Utilizare

Pe Windows înlocuiește `./meteo` cu `.\meteo.cmd`; fără lansator: `python -m agent ...` din mediul virtual.

| Comandă | Ce face |
|---|---|
| `./meteo` | chat interactiv; la pornire, meniu cu starea furnizorilor (Enter = automat, cu rezervă) |
| `./meteo gui` | interfața grafică, la http://localhost:8501 (pornește și Ollama, dacă e instalat); oprire cu `Ctrl+C` |
| `./meteo --once "Va ploua mâine la Suceava?"` | o singură întrebare, apoi ieșire |
| `./meteo --provider ollama` | furnizor ales explicit (`gemini`, `mistral`, `ollama`, `lmstudio`, `auto`) |
| `./meteo -v` | arată și argumentele fiecărui apel de instrument |
| `./meteo --no-verify` | fără verificarea numerică (un apel LLM în minus) |
| `./meteo doctor` | diagnostic complet |
| `./meteo test` | teste offline (fără rețea și fără model) |
| `./meteo eval --provider ollama` | evaluarea pe cele 12 cazuri → `evaluation/results_ollama.md` |
| `./meteo inspector` | MCP Inspector (interfață web) pentru serverul MCP |
| `./meteo capture` | capturi de ecran SVG în `docs/screenshots/` |
| `./meteo package` | arhiva de predare `dist/proiect-meteo.zip`, verificată să nu conțină chei |

Comenzi în chat: `/help` · `/provider` (schimbă furnizorul) · `/verbose` · `/verify` · `/clear` · `/exit`.

### Interfața grafică

```bash
./meteo gui             # macOS / Linux; Windows: .\meteo.cmd gui
```

- **Bara laterală**: furnizorul (`automat` = cu rezervă) și starea fiecăruia, verificarea numerică, *Conversație nouă*.
  După ce pornești un model sau modifici starea unui server, apasă *Reverifică furnizorii*; după o modificare în `.env`,
  repornește aplicația.
- **Răspunsul**: concluzia modelului, panoul de verificare (valori confirmate și neconfirmate), graficele de temperatură
  și precipitații, tabelul, câte apeluri au venit din cache și lista pașilor agentului.
- Conversația se păstrează cât timp pagina rămâne deschisă. Tema luminoasă sau întunecată urmează sistemul și se poate
  schimba din meniul ⋮ → *Settings* (meniul propriu Streamlit este în engleză).

**Pe macOS**, dacă `./meteo` dă „permission denied” (arhiva ZIP pierde uneori dreptul de execuție): `chmod +x meteo`.

**Exemple de întrebări**

```text
Unde e mai bine să fac o drumeție sâmbătă: Suceava, Brașov sau Cluj?
A fost luna trecută mai ploioasă decât media la Iași?
Care a fost temperatura maximă la Cluj-Napoca în ultimele 7 zile?
Cât a plouat în total la Brașov între 1 și 15 octombrie 2026?
Ce temperatură e acum în Springfield?        → loc ambiguu: cere precizare
Cât a plouat la București în decembrie 2030? → „Nu pot răspunde cu aceste date”
```

Exemplu de ieșire (prescurtat):

```text
✓ geocode Suceava → Suceava, Județul Suceava, România · cache
✓ get_forecast Suceava → prognoză 2026-12-03 → 2026-12-04
            Suceava · Prognoză 2026-12-03 → 2026-12-04
 Data        Zi      Condiții        Max °C  Min °C  Precip. mm  Prob. %  Vânt km/h
 2026-12-04  vineri  ploaie slabă       1.9    -0.8         0.4       80       29.2
╭──────────────────────────── Răspuns ────────────────────────────╮
│ Da, mâine (vineri) va ploua slab la Suceava, cu o probabilitate │
│ de 80%. Temperatura va fi între -0,8 °C și 1,9 °C.              │
╰──────────────────────────────── ollama · qwen2.5:7b · 3 pași ───╯
╭─ Verificare ────────────────────────────────────────────────────╮
│ ✓ 3/3 valori confirmate de datele instrumentelor                │
╰─────────────────────────────────────────────────────────────────╯
```

## 3. Testarea separată a serverului MCP (MCP Inspector)

Serverul (`mcp_server/server.py`) e un proces MCP independent (transport stdio) și poate fi testat fără agent.

**Interfața web:**

```bash
./meteo inspector
# echivalent: npx -y @modelcontextprotocol/inspector .venv/bin/python mcp_server/server.py
# Windows:    npx -y @modelcontextprotocol/inspector .venv\Scripts\python.exe mcp_server\server.py
```

Se deschide browserul → **Connect** → tab-ul **Tools** → **List Tools**, apoi **Run Tool** cu:

| Instrument | Argumente | Rezultat așteptat |
|---|---|---|
| `geocode` | `oras = Suceava` | `status: "unique"`, coordonate |
| `geocode` | `oras = Springfield` | `status: "ambiguous"`, listă de candidați |
| `geocode` | `oras = Zorgonopolis` | `ok: false`, `error_type: "not_found"` |
| `get_forecast` | `lat = 47.63, lon = 26.25, zile = 3`, **înainte** de `geocode` | `error_type: "not_geocoded"` |
| `get_forecast` | aceleași valori, **după** `geocode` cu `oras = Suceava` | 3 rânduri zilnice + `summary` |
| `get_forecast` | `zile = 20` | `error_type: "invalid_input"` (max 16 zile) |
| `get_history` | `data_start = 1900-07-01, data_end = 1900-07-31` | `error_type: "no_data"` (arhiva începe în 1940) |
| `summarize_series` | `valori = [1, 2, 3, null]` | `count 3, min 1, max 3, mean 2, ignored 1` |

Serverul reține coordonatele cât timp rulează, deci cele două apeluri trebuie făcute în aceeași conexiune.

**Linia de comandă (fără browser, bun pentru capturi):**

```bash
npx -y @modelcontextprotocol/inspector --cli .venv/bin/python mcp_server/server.py --method tools/list
npx -y @modelcontextprotocol/inspector --cli .venv/bin/python mcp_server/server.py \
    --method tools/call --tool-name geocode --tool-arg oras=Springfield
```

Agentul consumă apoi același server: îl pornește ca subproces stdio, citește lista de instrumente (`list_tools`),
o convertește în formatul *function calling* OpenAI și o trimite furnizorului ales.

## 4. Arhitectură

```mermaid
flowchart LR
    U[Utilizator<br/>CLI rich / Streamlit] --> A[Agent<br/>buclă MAX_STEPS]
    A <--> L[Conector LLM<br/>OpenAI-compatibil<br/>retry + failover]
    L --- G[Gemini · cloud]
    L --- M[Mistral · cloud]
    L --- O[Ollama · local]
    L --- S[LM Studio · local]
    A <-->|MCP stdio| X[Server MCP<br/>4 instrumente]
    X --> W[(Open-Meteo<br/>geocoding · forecast · archive)]
    X --- C[(Cache SQLite<br/>cu TTL)]
    A --> V[Verificator<br/>valori + zile, în cod]
    V --> U
```

```text
meteo, meteo.cmd     lansatoare (macOS/Linux, Windows): venv, dependențe, .env, subcomenzi
agent/
  __main__.py        CLI: argumente, meniu de furnizori, chat, comenzi /...
  core.py            agentul: prompt de sistem, buclă LLM ↔ MCP, MAX_STEPS, failover, compactarea rezultatelor
  llm_client.py      furnizori, verificare disponibilitate, retry cu backoff exponențial + jitter
  verifier.py        componenta distinctivă: verificarea valorilor numerice și a zilelor săptămânii
  gui.py             interfața grafică Streamlit (doar afișare; folosește agentul din core.py)
  ui.py, doctor.py   interfața din terminal, diagnostic
mcp_server/
  server.py          serverul MCP (FastMCP): definițiile celor 4 instrumente
  weather_api.py     Open-Meteo: validări, geocodare cu țară implicită, prognoză, istoric, sumar
  cache.py, stats.py cache SQLite cu TTL; statistici calculate în cod
evaluation/          cases.json (12 cazuri) · run_eval.py · test_units.py · results_<furnizor>.md
scripts/             capture.py (capturi SVG) · package.py (arhivă de predare fără secrete)
docs/                DEMO.md (scenariul video, capturi) · screenshots/
```

## 5. Cum funcționează

1. **Bucla agentului** (`agent/core.py`): modelul primește întrebarea, promptul de sistem (cu data de azi și un
   calendar pe 16 zile calculat în cod) și lista de instrumente MCP. Cât timp cere instrumente, agentul le execută și
   îi trimite rezultatele; se oprește la răspunsul final sau la `MAX_STEPS` apeluri către model.
2. **Erori ca date**: orice problemă (argumente JSON invalide, instrument inexistent, loc negăsit, API căzut,
   excepție în server) devine `{"ok": false, "error_type": ..., "error": ...}` și ajunge la model, care o poate
   corecta sau explica. Bucla nu se oprește niciodată din cauza unui instrument.
3. **Retry**: erorile temporare ale furnizorului (429, 5xx, timeout, conexiune) se reîncearcă de `LLM_MAX_RETRIES`
   ori, cu backoff exponențial cu jitter (`LLM_BACKOFF_BASE · 2^(n-1)`, plafonat la `LLM_BACKOFF_MAX`) și respectând
   `Retry-After`. O cotă epuizată (serverul cere o așteptare mai lungă decât plafonul) nu se mai reîncearcă: eroarea
   urcă imediat. Serverul MCP are propriul retry cu jitter pentru Open-Meteo.
4. **Failover**: în modul `auto`, la o eroare definitivă întrebarea se reia de la capăt pe următorul furnizor
   funcțional (ordinea din `PROVIDER_ORDER`); datele vin din cache, deci reluarea e ieftină.
5. **Geocodare sigură**: căutare întâi în `DEFAULT_COUNTRY`; statusuri `unique`, `ambiguous` (cere precizare),
   `confirm` (loc existent doar în altă țară: cere confirmare), `not_found`. `get_forecast` și `get_history` acceptă
   **doar coordonate returnate de `geocode`** (toleranță 0,01° ≈ 1 km pentru rotunjiri); altfel întorc eroarea
   `not_geocoded`, ca date. Dacă modelul renunță în loc să apeleze `geocode`, agentul îi reamintește o singură dată. Sunt acceptate și coordonatele
   variantelor ambigue, ca agentul să poată continua după ce utilizatorul precizează.
6. **Tabele generate de cod**: valorile zilnice sunt afișate direct din rezultatele instrumentelor; modelul scrie doar
   concluzia, deci nu poate „strica” tabelul.
7. **Verificator** (`agent/verifier.py`): un apel LLM separat extrage valorile numerice din răspuns; comparația cu
   datele instrumentelor se face **în cod** (toleranță de rotunjire, valori derivate: diferențe, sume, procente;
   coordonatele și populația sunt excluse). Perechile „zi + dată” sunt verificate tot în cod.
8. **Cache**: SQLite cu TTL (geocodare 30 de zile, prognoză 1 oră, istoric 7 zile). O eroare SQLite dezactivează
   cache-ul, dar nu oprește instrumentele.

## 6. Configurare (`.env`)

Toate setările au valori implicite în `.env.example`. Cheile reale stau doar în `.env`, care e în `.gitignore` și
este exclus din arhiva de predare (`./meteo package` refuză arhivarea dacă găsește o cheie în fișierele incluse).

| Variabilă | Implicit | Rol |
|---|---|---|
| `PROVIDER` | `auto` | furnizorul implicit; `auto` = meniu + failover |
| `PROVIDER_ORDER` | `gemini,mistral,ollama,lmstudio` | ordinea de preferință pentru `auto` |
| `GEMINI_MODEL` / `MISTRAL_MODEL` | `gemini-3.5-flash-lite` / `mistral-small-latest` | modele cloud |
| `OLLAMA_MODEL`, `OLLAMA_REASONING` | `qwen2.5:7b`, `none` | model local; „thinking” oprit = de ~50× mai rapid |
| `OLLAMA_BASE_URL`, `LMSTUDIO_BASE_URL` | `:11434/v1`, `:1234/v1` | adrese (și porturi) locale configurabile |
| `MAX_STEPS` | `10` | apeluri maxime către model pentru o întrebare |
| `VERIFY` | `1` | verificarea numerică |
| `TOOL_RESULT_MAX_CHARS` | `6000` | peste această lungime, modelul primește doar `summary` |
| `LLM_MAX_RETRIES`, `LLM_BACKOFF_BASE`, `LLM_BACKOFF_MAX`, `LLM_TIMEOUT` | `4`, `1`, `30`, `120` | retry și timeout |
| `DEFAULT_COUNTRY` | `RO` | țara în care se caută întâi localitățile |
| `CACHE_PATH`, `CACHE_TTL_*` | `.cache/weather.sqlite`, 30 zile / 1 h / 7 zile | cache |

## 7. Evaluare

```bash
./meteo test                                   # 20 de teste offline
./meteo eval --provider ollama                 # 12 cazuri, model local
./meteo eval --provider gemini --delay 15      # 12 cazuri, cloud (pauză pentru limita gratuită pe minut)
./meteo eval --provider ollama --cases 2,3     # doar câteva cazuri
```

Cele 12 cazuri (`evaluation/cases.json`) acoperă prognoza simplă, comparația între orașe, istoricul față de medie,
locuri inexistente și ambigue, date în viitor sau înainte de 1940, întrebări din afara domeniului, limita de 16 zile
și totaluri pe interval. Fiecare caz are verificări automate: instrumente care trebuie / nu trebuie apelate și
expresii regulate pe răspuns. Rezultatele (tabel Markdown cu pași, timp, valori confirmate) ajung în
`evaluation/results_<furnizor>.md`. Rezultatele măsurate sunt în [RAPORT.md](RAPORT.md).

## 8. Limite cunoscute

- Modelele locale mici (4B) aleg corect instrumentele, dar pot greși concluzia la contexte lungi sau datele relative.
  Verificatorul și tabelele generate de cod limitează efectul, dar nu îl elimină.
- Contextul implicit Ollama (4096 tokeni) e mic pentru întrebări cu mai multe orașe; vezi nota de la instalare.
- Planurile gratuite cloud au limite de cereri și perioade de supraîncărcare (429/503); retry-ul și failover-ul le
  atenuează, dar o evaluare completă poate cere pauze (`--delay`).
- Serverul garantează că vin coordonatele din `geocode`, nu și că modelul a cerut locul potrivit sau că a așteptat
  precizarea la un loc ambiguu; acestea depind de prompt și sunt urmărite prin evaluare.
- În interfața grafică, o întrebare întreruptă continuă în fundal până se termină și poate încetini următoarea.
- Extragerea valorilor pentru verificare depinde de LLM; confirmarea valorilor derivate e euristică.
- Open-Meteo: prognoză de maximum 16 zile, date zilnice (nu orare), arhivă din 1940, cu o întârziere de câteva zile.
