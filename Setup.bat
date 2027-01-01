@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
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
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File setup\bootstrap.ps1 Install
set "rc=%errorlevel%"
if /i not "%~1"=="--quiet" pause
:end
popd
exit /b %rc%
