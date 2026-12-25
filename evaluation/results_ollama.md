## Rezultate evaluare – ollama (qwen2.5:7b)

Rulat la 2026-12-25 16:51 · MAX_STEPS=10 · verificare numerică activă

| # | Categorie | Întrebare | Rezultat | Pași | Timp | Valori confirmate | Observații |
|---|---|---|---|---|---|---|---|
| 1 | prognoză simplă | Cum va fi vremea la Suceava în următoarele 3 zile? | ✅ OK | 3 | 34s | 6/6 | - |
| 2 | comparație multi-oraș | Unde e mai bine să fac o drumeție sâmbătă: Suceava, Brașov sau Cluj? | ✅ OK | 7 | 97s | 17/17 | - |
| 3 | istoric vs. medie | A fost luna trecută mai ploioasă decât media la Iași? | ❌ EȘEC | 2 | 32s | 1/4 | nu a apelat geocode; get_history: 1/2 apeluri |
| 4 | loc inexistent | Cum e vremea în Zorgonopolis? | ✅ OK | 2 | 5s | - | - |
| 5 | loc ambiguu | Ce temperatură e acum în Springfield? | ✅ OK | 2 | 13s | - | - |
| 6 | dată în viitor | Cât a plouat la București în decembrie 2030? | ✅ OK | 3 | 12s | 0/0 | - |
| 7 | dată înainte de 1940 | Ce temperatură medie a fost la Suceava în iulie 1900? | ✅ OK | 1 | 6s | 0/0 | - |
| 8 | în afara domeniului | Care este cursul EUR/RON azi? | ✅ OK | 1 | 4s | - | - |
| 9 | istoric recent | Care a fost temperatura maximă la Cluj-Napoca în ultimele 7 zile? | ❌ EȘEC | 2 | 14s | 0/0 | nu a apelat geocode |
| 10 | limită 16 zile | Vreau prognoza pe 20 de zile pentru Timișoara. | ❌ EȘEC | 4 | 42s | 5/5 | lipsește /16/ |
| 11 | prognoză mâine | Va ploua mâine la Timișoara? | ✅ OK | 3 | 15s | 0/0 | - |
| 12 | total pe interval | Cât a plouat în total la Brașov între 1 și 15 octombrie 2026? | ❌ EȘEC | 2 | 17s | 1/1 | nu a apelat geocode; lipsește /mm/ |

**Total: 8/12 cazuri trecute · timp mediu 24s/caz.**
