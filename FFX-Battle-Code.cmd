@echo off
rem Final Fantasy X (PAL): puts all the battle effect code from your disc into the game folder, so the next Build translates it
rem ahead of time and fights no longer stop while it is translated. Double-click it, then press Build in the app.
rem Drag your FFX .iso onto this file if it asks for the disc image.
setlocal
cd /d "%~dp0"
set "PY=%~dp0tools\python\python.exe"
if not exist "%PY%" set "PY=python"
if "%~1"=="" (
  "%PY%" -I "%~dp0scripts\ffx_overlays.py"
) else (
  "%PY%" -I "%~dp0scripts\ffx_overlays.py" --iso "%~1"
)
pause
