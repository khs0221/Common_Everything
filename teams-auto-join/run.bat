@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Please run setup.bat first.
    pause
    exit /b 1
)

echo Starting Teams Auto Join server...
echo Web UI: http://127.0.0.1:8765
echo Close this window or press Ctrl+C to stop.

start "" cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8765"
.venv\Scripts\python.exe app.py
pause
