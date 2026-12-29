@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3.11 or later is required.
  pause
  exit /b 1
)
py -3 -m venv .venv
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto failed
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\prepare-engine.ps1"
if errorlevel 1 goto failed
echo Setup complete. Run run.bat.
pause
exit /b 0
:failed
echo Setup failed. Review the error above.
pause
exit /b 1
