@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

set BACKEND_PORT=8018
set FRONTEND_PORT=5173
set PROJECT_ROOT=%~dp0

echo ========================================
echo UI Extract ROI - Service Restart Script
echo ========================================

echo.
echo [Step 1] Killing processes on port %BACKEND_PORT% (Backend)...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :%BACKEND_PORT% ^| findstr LISTENING') do (
    echo Killing process PID: %%a
    taskkill /PID %%a /F >nul 2>&1
)

echo.
echo [Step 2] Killing processes on port %FRONTEND_PORT% (Frontend)...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :%FRONTEND_PORT% ^| findstr LISTENING') do (
    echo Killing process PID: %%a
    taskkill /PID %%a /F >nul 2>&1
)

echo.
echo [Step 3] Killing uvicorn processes (only the one on port %BACKEND_PORT%)...
REM Only kill uvicorn on the target port, do NOT touch standalone MQ consumer process.
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :%BACKEND_PORT% ^| findstr LISTENING') do (
    echo Killing PID %%a (uvicorn on :%BACKEND_PORT%)
    taskkill /PID %%a /F >nul 2>&1
)

echo.
echo [Step 4] Killing vite/node processes...
taskkill /IM node.exe /F >nul 2>&1

echo.
echo [Step 5] Killing standalone MQ consumer process (consumer_main)...
REM MQ consumer 是独立进程(uvicorn 之外的另一个 python 进程),
REM 端口扫描只能拿到 uvicorn(它没监听 port),这里按窗口标题精确杀 'MQConsumer'.
REM 通过 wmic 找命令包含 'app.consumer_main' 的进程再杀,避免误伤.
for /f "skip=1 tokens=1" %%a in ('wmic process where "name='python.exe' and commandline like '%%app.consumer_main%%'" get processid 2^>nul') do (
    if not "%%a"=="" (
        echo Killing PID %%a (consumer_main)
        taskkill /PID %%a /F >nul 2>&1
    )
)

echo.
echo [Step 6] Waiting for ports to release...
ping -n 3 127.0.0.1 >nul

echo.
echo [Step 7] Starting Backend Service...
cd /d "%PROJECT_ROOT%\backend"
if exist "..\.venv\Scripts\python.exe" (
    REM Do NOT add --reload: watchdog watches .py files under backend/app/
    REM and auto-restarting the process tree will also kill the standalone
    REM MQ consumer process, causing RabbitMQ queue to accumulate.
    start "Backend" "..\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 0.0.0.0 --port %BACKEND_PORT%
    echo Backend service started on port %BACKEND_PORT%
) else (
    echo ERROR: Virtual environment not found at .venv\Scripts\python.exe
    echo Please run setup to create the venv first.
    pause
    exit /b 1
)

echo.
echo [Step 8] Starting Standalone MQ Consumer...
REM 必须等后端先跑起来,因为 consumer 会读 .env 与共享 DB / RabbitMQ
ping -n 2 127.0.0.1 >nul
if exist "..\.venv\Scripts\python.exe" (
    start "MQConsumer" "..\.venv\Scripts\python.exe" -m app.consumer_main
    echo MQ consumer process started (default 8 worker via MQ_DETECT_WORKERS)
) else (
    echo ERROR: Virtual environment not found, can not start MQ consumer.
)

echo.
echo [Step 9] Starting Frontend Service...
cd /d "%PROJECT_ROOT%\frontend"
if exist "node_modules" (
    start "Frontend" npm run dev
    echo Frontend service started on port %FRONTEND_PORT%
) else (
    echo WARNING: Frontend node_modules not found.
    echo Please run: cd "%PROJECT_ROOT%\frontend" ^&^& npm install
    pause
    exit /b 1
)

echo.
echo ========================================
echo Services restart complete!
echo Backend:  http://localhost:%BACKEND_PORT%
echo Frontend: http://localhost:%FRONTEND_PORT%
echo MQConsumer: standalone process, see window 'MQConsumer'
echo ========================================
echo Verify RabbitMQ Management (http://localhost:15672/) - Connections / Channels
echo should show 2 (uvicorn producer + consumer). Queue consumers=1 means OK.
echo ========================================
pause