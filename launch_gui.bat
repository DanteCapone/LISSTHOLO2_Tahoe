@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0launch_gui.ps1"
if errorlevel 1 (
  echo.
  echo The LISST-Holo2 GUI did not start. See the error above.
  pause
)
endlocal

