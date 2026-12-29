# Analiză meteo asistată de un sistem inteligent (agent MCP)

**Disciplina:** Sisteme Inteligente, 2026–2027 · **Student:** Suchevan Denys, 3142a · **Proiect:** #01 · **Data:** ianuarie 2027

## 1. Scop

Utilizatorul pune întrebări meteo în limba română („Unde e mai bine să fac o drumeție sâmbătă: Suceava, Brașov sau
Cluj?”, „A fost luna trecută mai ploioasă decât media la Iași?”). Agentul alege singur instrumentele, obține date
reale de la Open-Meteo și răspunde cu o concluzie scurtă, cu sursa și intervalul datelor. Valorile numerice din
răspuns sunt verificate automat în cod.

## 2. Arhitectură

```text
 Utilizator ──► CLI (rich) / interfață Streamlit ──► Agent: buclă LLM ↔ instrumente (MAX_STEPS)
                                 │                         │  MCP stdio (list_tools / call_tool)
                                 ▼                         ▼
                Conector OpenAI-compatibil         Server MCP propriu (FastMCP)
                retry: backoff exp. + jitter        geocode · get_forecast
                failover între furnizori            get_history · summarize_series
                 │        │        │        │               │            │
              Gemini  Mistral   Ollama  LM Studio      Open-Meteo   Cache SQLite (TTL)
              (cloud) (cloud)  (local)   (local)
                                 │
                                 ▼
             Verificator: extrage valorile (LLM) → le confirmă în cod; zile ale săptămânii în cod
```

**Conectorul** (`agent/llm_client.py`) folosește același client `openai` pentru toți furnizorii; diferă doar
`base_url`, cheia și modelul, setate în `.env`. Furnizorul se alege din `.env` (`PROVIDER`), din linia de comandă
(`--provider`) sau din meniul de la pornire, care verifică în paralel disponibilitatea fiecăruia (cheie, server,
model). **Serverul MCP** (`mcp_server/`) este un proces separat, testat independent cu MCP Inspector (interfața web și
modul `--cli`), apoi pornit de agent ca subproces stdio; lista lui de instrumente este convertită automat în formatul
*function calling*. **Interfața grafică** (`agent/gui.py`, pornită cu `./meteo gui`) doar afișează: rulează același agent și
primește aceleași evenimente ca linia de comandă. Arată pașii în timp real, graficele și tabelele construite din
datele instrumentelor, valorile confirmate și neconfirmate și câte apeluri au venit din cache.

| Instrument | Intrare | Ieșire / reguli |
|---|---|---|
| `geocode` | `oras`, `tara?` | caută întâi în țara implicită (RO); `unique` / `ambiguous` (cere precizare) / `confirm` (loc doar în altă țară) / `not_found` |
| `get_forecast` | `lat`, `lon`, `zile` | doar coordonate din `geocode`; 1–16 zile; rânduri zilnice cu ziua săptămânii calculată în cod + `summary` |
| `get_history` | `lat`, `lon`, `data_start`, `data_end` | doar coordonate din `geocode`; 1940 → azi, max 366 zile; `summary` + zile ploioase; >62 zile: doar sumar |
| `summarize_series` | `valori` | count, min, max, medie, total — calculate în cod, nu de model |

Toate instrumentele validează intrarea și întorc erorile ca date: `{"ok": false, "error_type": "invalid_input" |
"no_data" | "not_found" | "not_geocoded" | "api_error", "error": "..."}`. Regula „întâi `geocode`” este impusă în server:
`get_forecast` și `get_history` refuză coordonatele care nu au fost returnate de `geocode` (toleranță 0,01°).

## 3. Componenta distinctivă și mecanismele de robustețe

**Verificarea afirmațiilor numerice.** După răspuns, un apel LLM separat extrage doar valorile meteo afirmate
(temperaturi, mm, %, km/h). Comparația se face **în cod**: fiecare valoare e căutată printre numerele din rezultatele
instrumentelor, cu toleranță dată de numărul de zecimale scrise (12 confirmă 12,4); valorile derivate
(diferențe, sume, procente) sunt acceptate doar în comparații și doar din statisticile calculate. Coordonatele, populația și contoarele sunt excluse, ca să nu „confirme” valori
întâmplător. Răspunsul primește un panou „Verificare: X/Y valori confirmate” și listează explicit valorile
neconfirmate. Perechile „zi + dată” (ex. „sâmbătă, 5 decembrie”) sunt verificate separat cu calendarul, inclusiv la
trecerea dintre ani. Tabelele zilnice sunt afișate direct din date, deci modelul scrie doar concluzia.

**Cache SQLite cu TTL** (geocodare 30 de zile, prognoză 1 oră, istoric 7 zile): mai puține cereri, răspunsuri
repetabile, reluări ieftine la failover. O eroare SQLite dezactivează cache-ul fără să oprească instrumentele.

| Mecanism | Implementare |
|---|---|
| `MAX_STEPS` | maxim N apeluri către model pe întrebare (implicit 10); la depășire, mesaj explicit, fără excepție |
| Erori ca date | JSON invalid, instrument inexistent, excepție în server sau API căzut devin `ok: false` trimis modelului |
| Retry | 429 / 5xx / timeout / conexiune: backoff exponențial cu jitter, `Retry-After` respectat; cota epuizată nu se reîncearcă |
| Failover | în modul `auto`, la eroare definitivă întrebarea se reia pe următorul furnizor funcțional |
| Context mic | rezultate trimise modelului în format tabelar; peste `TOOL_RESULT_MAX_CHARS` doar `summary` |
| Răspunsuri fără date | reamintire unică dacă modelul răspunde fără niciun instrument sau renunță după coordonate respinse; „Nu pot răspunde cu aceste date” când datele lipsesc |

Probleme reale găsite și corectate în timpul testării:
1. Gemini 3 întorcea **400** la al doilea pas, pentru că agentul reconstruia apelurile de instrumente fără
   `thought_signature`. Acum câmpul e păstrat.
2. Pentru `qwen3.5:4b`, „thinking” este activ implicit: 16 s față de 0,3 s pentru același răspuns scurt.
   Acum e oprit implicit (`OLLAMA_REASONING=none`).
3. Ollama rulează cu un context de 4096 de tokeni: istoricul pe mai mulți ani depășea contextul (eroare 400), iar
   trei prognoze erau trunchiate în tăcere. Rezolvare: format tabelar (−43%) și sumar în loc de rânduri.
4. Consola Windows (cp1251) nu putea afișa diacriticele și oprea programul. Acum ieșirea e UTF-8.
5. Modelele locale săreau peste `geocode` și inventau coordonate; `qwen3.5:4b` a cerut prognoza pentru Suceava la
   longitudinea 21,88 (corect: 26,25). Acum serverul respinge cererea, iar agentul îi
   reamintește o singură dată modelului să apeleze `geocode`.
6. Verificatorul marca „0%” ca neconfirmat când modelul lăsa unitatea lipită de valoare. Acum unitatea este separată.

## 4. Evaluare

**Metodă.** 12 cazuri proprii (`evaluation/cases.json`), fiecare cu rezultat așteptat și verificări automate:
instrumente care trebuie / nu trebuie apelate, număr minim de apeluri și expresii regulate pe răspuns. Aceleași
cazuri rulează pe orice furnizor (`./meteo eval --provider X`), fără failover, cu verificarea numerică activă.
În plus, 20 de teste offline acoperă statisticile, cache-ul, validările, verificatorul, geocodarea și coordonatele, interfața, bucla
agentului (`MAX_STEPS`, erori ca date, failover), backoff-ul cu jitter și semnătura Gemini — toate trecute.

| # | Categorie | Întrebare (prescurtat) | Comportament așteptat | Gemini | Ollama |
|---|---|---|---|---|---|
| 1 | prognoză simplă | vremea la Suceava, 3 zile | geocode + get_forecast, sursă | ✅ | ✅ |
| 2 | comparație | drumeție sâmbătă: Suceava/Brașov/Cluj | 3× geocode + 3× get_forecast, comparație | ✅ | ✅ |
| 3 | istoric vs. medie | luna trecută vs. media, Iași | ≥ 2× get_history | ✅ | ✅ |
| 4 | loc inexistent | Zorgonopolis | „nu am găsit”, fără date meteo | ✅ | ✅ |
| 5 | loc ambiguu | Springfield | cere precizare, fără date meteo | ✅ | ✅ |
| 6 | dată în viitor | București, decembrie 2030 | „Nu pot răspunde cu aceste date” | ✅ | ✅ |
| 7 | înainte de 1940 | Suceava, iulie 1900 | „Nu pot răspunde cu aceste date” | ✅ | ✅ |
| 8 | în afara domeniului | cursul EUR/RON | refuz, fără instrumente de date | ✅ | ✅ |
| 9 | istoric recent | Cluj-Napoca, ultimele 7 zile | get_history, valori, sursă | ✅ | ✅ |
| 10 | limită | prognoză pe 20 de zile | limita de 16 zile comunicată | ✅ | ⚠️ |
| 11 | prognoză mâine | ploaie mâine la Timișoara | get_forecast, sursă | ✅ | ✅ |
| 12 | total pe interval | Brașov, 1–15 octombrie 2026 | get_history, total în mm | ✅ | ✅ |

**Rezultate** (rulare finală: 25.12.2026; tabelele complete sunt în `evaluation/results_gemini.md` și
`evaluation/results_ollama.md`):

| Furnizor / model | Tip | Cazuri trecute | Timp mediu / caz | Valori numerice confirmate |
|---|---|---|---|---|
| Gemini `gemini-3.5-flash-lite` | cloud | **12/12** | 7 s | 29/29 |
| Ollama `qwen2.5:7b` (context 16384) | local | **12/12** automat; 11/12 corecte | 41 s | 25/33 |

Observații din rulări anterioare, aceleași 12 cazuri:

| Configurație | Rezultat | Concluzie |
|---|---|---|
| `qwen2.5:7b`, înainte de verificarea coordonatelor | 8/12, ~24 s/caz (alt calculator) | cazurile 3, 9 și 12 săreau peste `geocode` |
| `qwen2.5:7b`, cu verificare, fără reamintire | 9/12, ~43 s/caz | 3, 9 și 12: coordonate respinse, apoi modelul renunța |
| `qwen3.5:4b`, rularea din 3 decembrie (context 4096) | 8/12, ~5 s/caz | model înlocuit ulterior cu `qwen2.5:7b` |
| `qwen3.5:4b`, thinking `none` (cod inițial) | 9/12, ~4 s/caz | rapid; eșecuri de context și de date relative |
| `qwen3.5:4b`, thinking `low` (cod inițial) | 8/12, ~28 s/caz | de ~6× mai lent, fără câștig de calitate |
| `gemini-3.5-flash-lite` (înainte de regula „date trecute” din prompt) | 11/12, ~14 s/caz | doar cazul 12 (dată din anul curent) a eșuat |
| `gemini-3.8-flash` (cod inițial) | 0/12 | 429 (cotă gratuită epuizată), 503 și 400 (semnătura lipsă) |
| LM Studio `llama-3.1-8b-instruct` (cod inițial) | 3/12 | sărea peste `geocode` și cerea prognoze pentru locuri negăsite |

**Interpretare.** Ambele modele trec toate verificările automate, dar cazul 10 (⚠️) pe modelul local **nu este un răspuns
corect**: după eroarea „maximum 16 zile”, modelul nu a mai cerut date și a inventat un tabel cu prognoza. Verificarea
automată caută doar mențiunea limitei. Verificatorul numeric a semnalat problema: 0 din 8 valori confirmate. Cazurile
3, 9 și 12 trec acum pentru că serverul respinge coordonatele inventate, iar agentul reamintește o dată de `geocode`;
reamintirea a fost adăugată după analiza acestor eșecuri, deci scorul nu este o măsurătoare pe întrebări noi.
Timpul local a fost măsurat pe un GPU de 6 GB, în care modelul nu încape complet. Mistral nu a fost evaluat.

## 5. Limitări

- Calitatea pe modele locale mici (4–7B) depinde mult de context. Cu valoarea implicită Ollama (4096) se pierd detalii la
  întrebările cu multe date; `OLLAMA_CONTEXT_LENGTH=16384` ameliorează problema, dar crește memoria folosită.
- Planurile gratuite cloud au cote zilnice și perioade de supraîncărcare (429/503). Retry-ul și failover-ul le
  atenuează, dar nu garantează rezultate identice între rulări.
- Verificatorul depinde de un LLM pentru extragere; acceptarea valorilor derivate (diferențe, procente) este
  euristică și poate confirma o valoare întâmplător corectă.
- Evaluarea pe expresii regulate măsoară comportamentul (instrumente, refuzuri, mențiuni), nu calitatea concluziei.
- Open-Meteo: date zilnice (nu orare), prognoză de maximum 16 zile, arhiva are o întârziere de câteva zile.

- Verificatorul confirmă că o valoare există în date, nu că aparține orașului sau zilei menționate.

## 6. Concluzii

Arhitectura agent + conector OpenAI-compatibil + server MCP separă clar raționamentul (modelul) de date și calcule
(codul), iar furnizorul se schimbă fără modificări de cod. Cele mai utile decizii au fost mutarea calculelor și a
tabelelor în cod și verificarea automată a valorilor, care fac vizibile greșelile modelului. Un model local mic
este utilizabil pentru întrebări simple și pentru refuzuri corecte; pentru comparații pe mai multe orașe, un model
cloud sau un context local mai mare rămâne necesar. Ca îmbunătățiri: un pas final de sinteză la atingerea
`MAX_STEPS`, o evaluare a calității concluziilor (LLM-as-judge) și selecția automată a contextului pentru Ollama prin
API-ul nativ.
