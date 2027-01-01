@echo off
setlocal
cd /d "%~dp0"
if not exist ".gui\Scripts\python.exe" (
  py -3.12 -m venv .gui || goto fail
)
.gui\Scripts\python.exe -c "import PySide6.QtWidgets" 2>nul || (
  .gui\Scripts\python.exe -m pip install PySide6-Essentials==6.12.1 || goto fail
)
.gui\Scripts\python.exe app.py || goto fail
exit /b 0
:fail
pause
exit /b 1
