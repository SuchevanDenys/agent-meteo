@echo off
rem Lansator Meteo Agent pentru Windows (echivalentul ./meteo). Prima rulare pregateste totul.
rem   meteo.cmd                chat interactiv (meniu de furnizori)
rem   meteo.cmd gui            interfata grafica in browser (porneste si Ollama, daca e instalat)
rem   meteo.cmd --once "Va ploua maine la Suceava?"   [--provider gemini/mistral/ollama/lmstudio]
rem   meteo.cmd doctor         diagnostic
rem   meteo.cmd test           teste unitare offline
rem   meteo.cmd eval [...]     evaluare (ex: meteo.cmd eval --provider ollama)
rem   meteo.cmd inspector      MCP Inspector (necesita Node.js)
rem   meteo.cmd capture [...]  capturi SVG in docs\screenshots
rem   meteo.cmd package        arhiva de predare dist\proiect-meteo.zip (fara secrete)
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONWARNINGS=ignore

if not exist .venv\Scripts\python.exe (
  echo Creez mediul virtual...
  py -3 -m venv .venv 2>nul || python -m venv .venv || (echo Nu am gasit Python 3.10+. Instaleaza-l de pe python.org & exit /b 1)
)
rem dependentele se reinstaleaza doar daca requirements.txt s-a schimbat
fc /b requirements.txt .venv\.deps.txt >nul 2>nul || (
  echo Instalez dependentele...
  .venv\Scripts\python.exe -m pip install -q -r requirements.txt || exit /b 1
  copy /y requirements.txt .venv\.deps.txt >nul
)
if not exist .env (
  copy .env.example .env >nul
  echo Am creat .env din .env.example. Completeaza GEMINI_API_KEY / MISTRAL_API_KEY sau porneste Ollama.
)

set PY=.venv\Scripts\python.exe
if "%~1"=="gui"       goto gui
if "%~1"=="doctor"    ( %PY% -m agent.doctor & exit /b )
if "%~1"=="test"      ( %PY% -m evaluation.test_units & exit /b )
if "%~1"=="package"   ( %PY% scripts\package.py & exit /b )
if "%~1"=="inspector" ( npx -y @modelcontextprotocol/inspector %PY% mcp_server\server.py & exit /b )
if "%~1"=="eval"      ( %PY% -m evaluation.run_eval %2 %3 %4 %5 %6 %7 %8 %9 & exit /b )
if "%~1"=="capture"   ( %PY% scripts\capture.py %2 %3 %4 %5 %6 %7 %8 %9 & exit /b )
%PY% -m agent %*
exit /b

:gui
if not defined OLLAMA_CONTEXT_LENGTH set OLLAMA_CONTEXT_LENGTH=16384
rem daca Ollama ruleaza deja, a doua pornire se opreste singura
where ollama >nul 2>nul && start "Ollama" /min ollama serve
%PY% -m streamlit run agent\gui.py %2 %3 %4 %5 %6 %7 %8 %9
