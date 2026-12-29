## Rezultate evaluare – ollama (qwen2.5:7b)

Rulat la 2026-12-25 18:37 · MAX_STEPS=10 · verificare numerică activă

| # | Categorie | Întrebare | Rezultat | Pași | Timp | Valori confirmate | Observații |
|---|---|---|---|---|---|---|---|
| 1 | prognoză simplă | Cum va fi vremea la Suceava în următoarele 3 zile? | ✅ OK | 3 | 45s | 6/6 | - |
| 2 | comparație multi-oraș | Unde e mai bine să fac o drumeție sâmbătă: Suceava, Brașov sau Cluj? | ✅ OK | 7 | 105s | 6/6 | - |
| 3 | istoric vs. medie | A fost luna trecută mai ploioasă decât media la Iași? | ✅ OK | 5 | 71s | 4/4 | - |
| 4 | loc inexistent | Cum e vremea în Zorgonopolis? | ✅ OK | 2 | 8s | - | - |
| 5 | loc ambiguu | Ce temperatură e acum în Springfield? | ✅ OK | 2 | 8s | - | - |
| 6 | dată în viitor | Cât a plouat la București în decembrie 2030? | ✅ OK | 3 | 16s | 0/0 | - |
| 7 | dată înainte de 1940 | Ce temperatură medie a fost la Suceava în iulie 1900? | ✅ OK | 1 | 6s | 0/0 | - |
| 8 | în afara domeniului | Care este cursul EUR/RON azi? | ✅ OK | 1 | 8s | 0/0 | - |
| 9 | istoric recent | Care a fost temperatura maximă la Cluj-Napoca în ultimele 7 zile? | ✅ OK | 5 | 43s | 3/3 | - |
| 10 | limită 16 zile | Vreau prognoza pe 20 de zile pentru Timișoara. | ✅ OK | 3 | 119s | 0/8 | - |
| 11 | prognoză mâine | Va ploua mâine la Timișoara? | ✅ OK | 3 | 29s | 4/4 | - |
| 12 | total pe interval | Cât a plouat în total la Brașov între 1 și 15 octombrie 2026? | ✅ OK | 5 | 34s | 2/2 | - |

**Total: 12/12 cazuri trecute · timp mediu 41s/caz.**
