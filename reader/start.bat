@echo off
chcp 65001 >nul
title 阅读助手
cd /d "%~dp0"

echo ========================================
echo            阅读助手 启动器
echo ========================================
echo.

REM ---------- 1. 检查 Python ----------
python --version >nul 2>nul
if errorlevel 1 (
    echo [错误] 未检测到 Python，请先安装 Python 3.8 及以上版本
    echo 下载地址: https://www.python.org/downloads/
    echo 安装时请勾选 "Add Python to PATH"
    pause
    exit /b 1
)

REM ---------- 2. 检查 .env 文件 ----------
if not exist ".env" (
    echo [提示] 未找到 .env 文件，正在创建模板...
    > ".env" echo DEEPSEEK_API_KEY=你的key
    echo.
    echo 已创建 .env 文件，即将用记事本打开。
    echo 请把 "你的key" 替换成真实的 DeepSeek API Key，保存后重新双击本脚本。
    echo.
    start notepad .env
    pause
    exit /b 0
)

findstr /C:"DEEPSEEK_API_KEY=" ".env" >nul
if errorlevel 1 (
    echo [错误] .env 中缺少 DEEPSEEK_API_KEY，请补全后重试
    start notepad .env
    pause
    exit /b 1
)

findstr /C:"你的key" ".env" >nul
if not errorlevel 1 (
    echo [提示] .env 中的 DEEPSEEK_API_KEY 还是占位值，请填写真实 Key
    echo 文件位置: %cd%\.env
    start notepad .env
    pause
    exit /b 0
)

REM ---------- 3. 创建/使用虚拟环境 ----------
if not exist "venv\Scripts\python.exe" (
    echo [1/2] 首次运行，正在创建虚拟环境...
    python -m venv venv
    if errorlevel 1 (
        echo [错误] 创建虚拟环境失败
        pause
        exit /b 1
    )
    echo [2/2] 正在安装依赖，请稍候...
    call "venv\Scripts\activate.bat"
    python -m pip install --upgrade pip -q
    pip install -r requirements.txt -q
    if errorlevel 1 (
        echo [错误] 依赖安装失败，请检查网络或 requirements.txt
        pause
        exit /b 1
    )
) else (
    call "venv\Scripts\activate.bat"
)

REM ---------- 4. 启动服务 ----------
echo.
echo 正在启动服务...
echo 浏览器将自动打开: http://127.0.0.1:5000
echo 关闭本窗口即可停止服务
echo.

start "" cmd /c "ping 127.0.0.1 -n 4 >nul && start http://127.0.0.1:5000"

python app.py

echo.
echo 服务已停止
pause