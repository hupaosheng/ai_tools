@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo === DeepSeek Chat Web ===

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] 创建虚拟环境...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    if errorlevel 1 (
        echo 创建虚拟环境失败，请确认已安装 Python 3.10+ 并加入 PATH
        pause
        exit /b 1
    )
)

echo [2/3] 安装/更新依赖...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
    echo 依赖安装失败
    pause
    exit /b 1
)

echo [3/3] 启动服务：http://localhost:8000
start "" http://localhost:8000
".venv\Scripts\python.exe" -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload

pause