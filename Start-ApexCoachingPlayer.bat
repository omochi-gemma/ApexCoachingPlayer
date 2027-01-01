@echo off
setlocal
title Apex Coaching Player v1.0 RC
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if exist "%PY%" goto check
python -c "import sys;sys.exit(sys.version_info[:2]!=(3,12))" >nul 2>&1
if errorlevel 1 goto pythonError
python -m venv .venv
if errorlevel 1 goto failed
:check
"%PY%" player\runtime7.py
if errorlevel 2 goto failed
if not errorlevel 1 goto launch
echo Installing the tested dependency versions...
"%PY%" -m pip install -r player\requirements.txt
if errorlevel 1 goto failed
"%PY%" player\runtime7.py
if errorlevel 1 goto failed
:launch
if /i "%~1"=="--check" exit /b 0
"%PY%" player\main.py
if errorlevel 1 goto failed
exit /b 0
:pythonError
echo Install Python 3.12 x64 with PATH enabled.
:failed
echo Startup failed. See README.md and the error above.
if /i not "%~1"=="--check" pause
exit /b 1
