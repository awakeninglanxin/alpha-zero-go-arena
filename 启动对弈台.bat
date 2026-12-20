@echo off
chcp 936 >nul
title AlphaZero Go Arena - port 8772
cd /d "%~dp0server"

set "PY=D:\Program Files\Python312\python.exe"
if not exist "%PY%" set "PY=python"

netstat -ano | findstr /C:"LISTENING" | findstr /C:":8772 " >nul 2>&1
if not errorlevel 1 goto already_running

echo ============================================================
echo   两人围棋 . AlphaZero 对弈台 + 导师
echo   Port : 8772
echo   URL  : http://127.0.0.1:8772/
echo.
echo   浏览器会自动打开（不要设置 GO_NO_BROWSER）。
echo   关闭本窗口即停止服务。
echo ============================================================
start "" "http://127.0.0.1:8772/"
"%PY%" app.py
goto :eof

:already_running
echo 服务已在 8772 端口运行，直接打开页面。
start "" "http://127.0.0.1:8772/"
"%PY%" -c "import webbrowser;webbrowser.open('http://127.0.0.1:8772/')"
pause
