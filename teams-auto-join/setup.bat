@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo [1/3] Python 가상환경(.venv)을 생성합니다...
if not exist ".venv" (
    python -m venv .venv
    if errorlevel 1 (
        echo [오류] Python이 설치되어 있지 않거나 PATH에 등록되지 않았습니다.
        pause
        exit /b 1
    )
)

echo [2/3] 필요한 패키지를 설치합니다...
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\pip.exe install -r requirements.txt
if errorlevel 1 (
    echo [오류] 패키지 설치에 실패했습니다.
    pause
    exit /b 1
)

echo [3/3] 설치가 완료되었습니다!
echo 이제 run.bat 을 실행하여 프로그램을 시작하세요.
echo (Windows에 설치된 Google Chrome을 그대로 사용합니다.)
pause
