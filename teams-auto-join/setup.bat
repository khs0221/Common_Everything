@echo off
cd /d "%~dp0"

echo [1/3] Creating Python virtual environment (.venv)...
if not exist ".venv" (
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Python is not installed or not in PATH.
        pause
        exit /b 1
    )
)

echo [2/3] Installing required packages...
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\pip.exe install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install packages.
    pause
    exit /b 1
)

echo [3/3] Setup complete!
echo Now run run.bat to start the server.
