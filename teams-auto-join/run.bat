@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo 먼저 setup.bat 을 실행해 환경을 설치해 주세요.
    pause
    exit /b 1
)

echo Teams 자동 회의 참석 서버를 시작합니다...
echo 웹 화면: http://127.0.0.1:8765
echo 종료하려면 이 창을 닫거나 Ctrl+C 를 누르세요.

start "" cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8765"
.venv\Scripts\python.exe app.py
pause
