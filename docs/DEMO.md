# Demo video (5 minute) și capturi de ecran

## A. Pregătire (cu 10 minute înainte de înregistrare)

1. Pornește Ollama și verifică modelul: `ollama list` trebuie să conțină `qwen3.5:4b`.
   Opțional, pentru întrebări cu mai multe orașe: `OLLAMA_CONTEXT_LENGTH=16384`, apoi repornește Ollama.
2. Rulează diagnosticul și încălzește cache-ul (răspunsurile din demo vor fi mai rapide):

   ```powershell
   .\meteo.cmd doctor
   .\meteo.cmd --provider ollama --once "Va ploua mâine la Timișoara?"
   ```
3. Terminal: font mare (16–18 pt), fereastră ~110 coloane, temă întunecată, notificările oprite.
4. Ține deschise trei taburi: terminalul, browserul (pentru MCP Inspector) și `RAPORT.md` (secțiunea Evaluare).
5. Pe macOS/Linux folosește `./meteo` în loc de `.\meteo.cmd`.

## B. Scenariul (5:00)

| Timp | Ce arăți | Ce spui (pe scurt) |
|---|---|---|
| **0:00–0:30** | `README.md`, diagrama de arhitectură | „Agent CLI în Python + conector OpenAI-compatibil pentru 4 furnizori + server MCP propriu cu 4 instrumente pe Open-Meteo. Componenta distinctivă: verificarea în cod a valorilor numerice și a zilelor, plus cache SQLite cu TTL.” |
| **0:30–1:20** | `.\meteo.cmd inspector` → Connect → Tools → List Tools; rulează `geocode` cu `Springfield` (ambiguous) și `get_forecast` cu `zile = 20` (eroare `invalid_input`) | „Serverul MCP e testat separat, fără agent. Erorile sunt date structurate cu `error_type`, nu excepții.” |
| **1:20–1:45** | `.\meteo.cmd doctor` | „Doctorul verifică furnizorii (2 cloud, 2 locali), serverul MCP, cache-ul și că `.env.example` nu conține chei.” |
| **1:45–2:45** | `.\meteo.cmd` → meniul de furnizori → Enter (auto) → *Unde e mai bine să fac o drumeție sâmbătă: Suceava, Brașov sau Cluj?* | Arată apelurile de instrumente în timp real, tabelele generate de cod, concluzia și panoul **Verificare** („X/Y valori confirmate”). |
| **2:45–3:30** | `/provider` → alege **ollama** → *Va ploua mâine la Timișoara?* | „Același agent, model local de 4B prin Ollama; «thinking» oprit, deci răspunde în câteva secunde. A doua rulare vine din cache (eticheta `· cache`).” |
| **3:30–4:10** | În același chat: *Cum e vremea în Zorgonopolis?*, apoi *Ce temperatură medie a fost la Suceava în iulie 1900?*; `/verbose` înainte | „Loc inexistent → `not_found` returnat modelului ca date; dată înainte de 1940 → «Nu pot răspunde cu aceste date». Bucla nu se oprește la erori, iar `MAX_STEPS` o limitează.” |
| **4:10–4:40** | `.\meteo.cmd test` | „15 teste offline, inclusiv MAX_STEPS, erori ca date, failover, backoff exponențial cu jitter și semnătura Gemini păstrată.” |
| **4:40–5:00** | `evaluation/results_ollama.md` și tabelul comparativ din `RAPORT.md` | „12 cazuri cu rezultat așteptat; local vs. cloud. Limitele: contextul mic al modelului local și cotele gratuite cloud.” |

**Rezervă dacă un furnizor cloud dă 429/503 în timpul înregistrării:** arată-l, pentru că e chiar demonstrația
failover-ului („↻ gemini a eșuat (RateLimitError); reiau întrebarea cu ollama”).

## C. Capturi de ecran pentru raport

Toate capturile terminalului se generează automat, ca imagini SVG curate (lățime fixă, culori păstrate):

```powershell
.\meteo.cmd capture --list          # lista scenelor
.\meteo.cmd capture                 # toate scenele -> docs\screenshots\*.svg (~5 minute)
.\meteo.cmd capture doctor local    # doar câteva (după nume parțial)
```

| Fișier | Conținut | Unde îl folosești |
|---|---|---|
| `00a-inspector-tools.svg` | MCP Inspector (CLI): cele 4 instrumente | Raport §2, video 0:30 |
| `00b-inspector-call.svg` | `geocode Springfield` → `ambiguous` | Raport §2 |
| `01-doctor.svg` | diagnostic: furnizori, MCP, cache | Raport §2 / anexă |
| `02-unit-tests.svg` | 15 teste offline trecute | Raport §4 |
| `03-cloud-compare.svg` | Gemini, comparație 3 orașe, cu verificare | Raport §3 |
| `04-local-forecast.svg` | Ollama, prognoză | Raport §4 (local) |
| `05-history-average.svg` | istoric vs. medie | anexă |
| `06-ambiguous.svg`, `07-not-found.svg`, `08-out-of-range.svg` | cazuri limită, erori ca date | Raport §3 |
| `09-cache-hit.svg` | a doua rulare, `· cache` | Raport §3 |

SVG-urile se deschid în orice browser. Pentru PNG: deschide SVG-ul în browser și fă o captură
(Windows: `Win + Shift + S`, macOS: `Cmd + Shift + 4`), sau tipărește-l ca PDF.

**Capturi care trebuie făcute manual:**

1. **MCP Inspector, interfața web**: `.\meteo.cmd inspector` → Connect → Tools → rulează `geocode` (`Suceava`).
   Captura trebuie să cuprindă lista de instrumente din stânga și răspunsul JSON din dreapta.
2. **Meniul de furnizori** (interactiv): `.\meteo.cmd` → captură la tabelul „Furnizori de model”.
3. **Failover** (opțional): failover-ul apare când un furnizor trece verificarea de la pornire, dar eșuează la
   întrebare. Un cont Mistral fără plan activ face exact asta (lista de modele merge, chat-ul răspunde `402`).
   Pune temporar `PROVIDER_ORDER=mistral,gemini,ollama` în `.env`, pornește `.\meteo.cmd`, apasă Enter (auto) și
   pune o întrebare: apare „↻ mistral a eșuat (APIStatusError); reiau întrebarea cu gemini”, iar subtitlul
   răspunsului începe cu „rezervă”. Readu apoi ordinea inițială. Același comportament e acoperit offline de
   testul `test_agent_failover_reia_intrebarea`.

## D. Arhiva de predare

```powershell
.\meteo.cmd test
.\meteo.cmd package       # dist\proiect-meteo.zip, fără .env, .venv, .cache; se oprește dacă găsește o cheie
```
