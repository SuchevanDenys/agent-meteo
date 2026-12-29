# Demo video (5 minute) și capturi de ecran

Comenzile sunt pentru **macOS** (și Linux). Pe Windows, înlocuiește `./meteo` cu `./meteo`.

## A. Pregătire (cu 10 minute înainte de înregistrare)

1. În Terminal, intră în folderul proiectului și verifică totul:

   ```bash
   cd ~/Downloads/agent-meteo-main     # folderul în care ai dezarhivat proiectul
   chmod +x meteo                      # doar dacă apare „permission denied”
   ollama list                         # trebuie să conțină qwen2.5:7b; altfel: ollama pull qwen2.5:7b
   ./meteo doctor
   ```
2. Pentru un context mai mare, închide aplicația Ollama din bara de meniu înainte de `./meteo gui`: comanda pornește
   atunci serverul Ollama cu 16384 de tokeni. Dacă aplicația rulează deja, rămâne valabilă setarea ei (*Settings*).
3. Pornește interfața și pune o dată întrebările din scenariu: modelul local se încarcă, iar datele intră în cache.

   ```bash
   ./meteo gui                         # se deschide http://localhost:8501; oprire cu Ctrl+C
   ```
4. Apasă *Conversație nouă*. Pregătește trei taburi de browser: interfața, MCP Inspector (`./meteo inspector`, într-un
   al doilea Terminal) și `RAPORT.md` / `docs/RAPORT.pdf`. Oprește notificările și mărește fontul (`Cmd +`).
5. Înregistrare pe macOS: `Cmd + Shift + 5` → *Record Selected Portion*, cu microfonul ales din *Options*.
   Nu deschide fișierul `.env` în timpul înregistrării.

## B. Scenariul (5:00)

| Timp | Ce arăți | Ce spui (pe scurt) |
|---|---|---|
| **0:00–0:30** | Interfața, ecranul de start | „Meteo Agent răspunde la întrebări despre vreme. Modelul alege instrumentele, datele vin de la Open-Meteo prin serverul meu MCP, iar valorile din răspuns sunt verificate în cod.” |
| **0:30–1:10** | Inspector: *Connect* → *Tools* → `get_forecast` cu `lat 47.63, lon 26.25, zile 3` → `not_geocoded`; apoi `geocode` cu `Suceava` și din nou `get_forecast` | „Serverul MCP are 4 instrumente și e testat separat. Nu acceptă coordonate inventate: doar cele returnate de `geocode`. Eroarea e un rezultat obișnuit, pe care modelul îl poate citi.” |
| **1:10–2:20** | Interfața, furnizor **gemini** → *Unde e mai bine să fac o drumeție sâmbătă: Suceava, Brașov sau Cluj?* | În timpul rulării: „Aici se văd pașii: geocodare, apoi prognoza pentru fiecare oraș.” La final: tabul *Comparație*, un oraș, panoul *Verificare*. „Graficele sunt construite din datele instrumentelor, nu din textul modelului.” |
| **2:20–3:10** | Furnizor **ollama** → *Va ploua mâine la Timișoara?*, apoi aceeași întrebare din nou | „Același agent, cu un model care rulează pe calculatorul meu. A doua oară datele vin din cache: se vede eticheta ⚡.” |
| **3:10–3:55** | *Ce temperatură e acum în Springfield?*, apoi *Cât a plouat la București în decembrie 2030?* | „La un loc ambiguu cere o precizare. Când nu există date, spune că nu poate răspunde, în loc să inventeze.” |
| **3:55–4:25** | Terminal: `./meteo test`, apoi `./meteo --provider ollama` (meniul și un răspuns, dacă e timp) | „20 de teste offline: limita de pași, erori ca date, reîncercări, coordonate, interfață. Agentul din linia de comandă folosește același cod.” |
| **4:25–5:00** | `RAPORT.md`, tabelul cu rezultate | „12 cazuri cu rezultat așteptat, pe model cloud și local.” Prezintă și eșecurile modelului local și limita verificatorului: confirmă că valoarea există în date, nu și că aparține orașului potrivit. |

**Dacă ceva nu merge în timpul înregistrării**

- *Gemini dă 429/503*: în modul **automat (cu rezervă)** agentul trece singur pe Ollama; pasul apare cu 🔁. Merită arătat.
- *Modelul local durează mult*: taie așteptarea la montaj și spune cât a durat; timpul apare sub răspuns.
- *Un răspuns greșit sau valori neconfirmate*: nu relua până „iese bine”. Explică ce a semnalat panoul de verificare.
- *Portul 8501 e ocupat*: `./meteo gui --server.port 8502`.

## C. Capturi de ecran pentru raport

Toate capturile terminalului se generează automat, ca imagini SVG curate (lățime fixă, culori păstrate):

```bash
./meteo capture --list          # lista scenelor
./meteo capture                 # toate scenele -> docs/screenshots/*.svg (~5 minute)
./meteo capture doctor local    # doar câteva (după nume parțial)
```

| Fișier | Conținut | Unde îl folosești |
|---|---|---|
| `00a-inspector-tools.svg` | MCP Inspector (CLI): cele 4 instrumente | Raport §2, video 0:30 |
| `00b-inspector-call.svg` | `geocode Springfield` → `ambiguous` | Raport §2 |
| `01-doctor.svg` | diagnostic: furnizori, MCP, cache | Raport §2 / anexă |
| `02-unit-tests.svg` | teste offline trecute | Raport §4 |
| `03-cloud-compare.svg` | Gemini, comparație 3 orașe, cu verificare | Raport §3 |
| `04-local-forecast.svg` | Ollama, prognoză | Raport §4 (local) |
| `05-history-average.svg` | istoric vs. medie | anexă |
| `06-ambiguous.svg`, `07-not-found.svg`, `08-out-of-range.svg` | cazuri limită, erori ca date | Raport §3 |
| `09-cache-hit.svg` | a doua rulare, `· cache` | Raport §3 |

SVG-urile se deschid în orice browser. Pentru PNG: deschide SVG-ul în browser și fă o captură
(Windows: `Win + Shift + S`, macOS: `Cmd + Shift + 4`), sau tipărește-l ca PDF.

**Capturi care trebuie făcute manual:**

1. **MCP Inspector, interfața web**: `./meteo inspector` → Connect → Tools → rulează `geocode` (`Suceava`).
   Captura trebuie să cuprindă lista de instrumente din stânga și răspunsul JSON din dreapta.
2. **Meniul de furnizori** (interactiv): `./meteo` → captură la tabelul „Furnizori de model”.
3. **Failover** (opțional): failover-ul apare când un furnizor trece verificarea de la pornire, dar eșuează la
   întrebare. Un cont Mistral fără plan activ face exact asta (lista de modele merge, chat-ul răspunde `402`).
   Pune temporar `PROVIDER_ORDER=mistral,gemini,ollama` în `.env`, pornește `./meteo`, apasă Enter (auto) și
   pune o întrebare: apare „↻ mistral a eșuat (APIStatusError); reiau întrebarea cu gemini”, iar subtitlul
   răspunsului începe cu „rezervă”. Readu apoi ordinea inițială. Același comportament e acoperit offline de
   testul `test_agent_failover_reia_intrebarea`.

## D. Arhiva de predare

```bash
./meteo test
./meteo package       # dist/proiect-meteo.zip, fără .env, .venv, .cache; se oprește dacă găsește o cheie
```
