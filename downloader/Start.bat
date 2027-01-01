@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0.." || exit /b 1
set "PSModulePath=%SystemRoot%\System32\WindowsPowerShell\v1.0\Modules"
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONNOUSERSITE=1"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "QT_PLUGIN_PATH="
set "QT_QPA_PLATFORM_PLUGIN_PATH="
set "IMAGEIO_FFMPEG_EXE="
set "PATH=%CD%\.runtime\tools\Scripts;%CD%\.runtime\ffmpeg-8.0.1-essentials_build\bin;%SystemRoot%\System32;%SystemRoot%;%SystemRoot%\System32\WindowsPowerShell\v1.0"
if /i "%~1"=="--check" goto check
if not exist ".runtime\tools\python.exe" goto missing
if not exist ".runtime\ready" goto missing
".runtime\tools\python.exe" -s "downloader\app.py"
set "rc=%errorlevel%"
if not "%rc%"=="0" goto failed
goto end
:check
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File setup\bootstrap.ps1 Check
set "rc=%errorlevel%"
goto end
:missing
set "rc=1"
:failed
echo Please run Setup.bat and Check-Environment.bat.
if /i not "%~1"=="--quiet" pause
:end
popd
exit /b %rc%
