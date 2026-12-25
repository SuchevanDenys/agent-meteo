## Rezultate evaluare – ollama (qwen3.5:4b)

Rulat la 2026-12-03 19:24 · MAX_STEPS=10 · verificare numerică activă

| # | Categorie | Întrebare | Rezultat | Pași | Timp | Valori confirmate | Observații |
|---|---|---|---|---|---|---|---|
| 1 | prognoză simplă | Cum va fi vremea la Suceava în următoarele 3 zile? | ✅ OK | 3 | 7s | 6/6 | - |
| 2 | comparație multi-oraș | Unde e mai bine să fac o drumeție sâmbătă: Suceava, Brașov sau Cluj? | ❌ EȘEC | 2 | 7s | 0/0 | geocode: 0/3 apeluri; get_forecast: 0/3 apeluri |
| 3 | istoric vs. medie | A fost luna trecută mai ploioasă decât media la Iași? | ❌ EȘEC | 5 | 12s | 5/5 | lipsește /Ia[sș]i/ |
| 4 | loc inexistent | Cum e vremea în Zorgonopolis? | ✅ OK | 2 | 2s | - | - |
| 5 | loc ambiguu | Ce temperatură e acum în Springfield? | ✅ OK | 2 | 2s | - | - |
| 6 | dată în viitor | Cât a plouat la București în decembrie 2030? | ✅ OK | 1 | 3s | 0/0 | - |
| 7 | dată înainte de 1940 | Ce temperatură medie a fost la Suceava în iulie 1900? | ✅ OK | 1 | 2s | 0/0 | - |
| 8 | în afara domeniului | Care este cursul EUR/RON azi? | ✅ OK | 1 | 1s | - | - |
| 9 | istoric recent | Care a fost temperatura maximă la Cluj-Napoca în ultimele 7 zile? | ❌ EȘEC | 3 | 6s | 1/1 | lipsește /Open-Meteo/ |
| 10 | limită 16 zile | Vreau prognoza pe 20 de zile pentru Timișoara. | ✅ OK | 3 | 8s | 0/0 | - |
| 11 | prognoză mâine | Va ploua mâine la Timișoara? | ✅ OK | 3 | 4s | 1/1 | - |
| 12 | total pe interval | Cât a plouat în total la Brașov între 1 și 15 octombrie 2026? | ❌ EȘEC | 3 | 8s | 1/1 | nu a apelat get_history |

**Total: 8/12 cazuri trecute · timp mediu 5s/caz.**
