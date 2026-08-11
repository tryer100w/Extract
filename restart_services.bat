@echo off
REM ============================================================
REM UI Extract ROI - Service Restart Script
REM Restarts backend (uvicorn), MQ consumer, frontend in order.
REM NOTE: --reload is NOT enabled on uvicorn because watchdog would
REM also kill the standalone consumer process and cause RabbitMQ
REM queue to accumulate.
REM ============================================================
chcp 65001 >nul
setlocal enabledelayedexpansion

set BACKEND_PORT=8018
REM Frontend port MUST match frontend/vite.config.js (server.port).
REM Mismatch here causes vite to silently bind a different port; the new
REM window then appears empty and the dev URL the user expects is dead.
set FRONTEND_PORT=3000
set PROJECT_ROOT=%~dp0

REM Resolve absolute paths up front (avoid fragile relative paths
REM when changing drive in 'cd /d' between steps).
set VENV_PY=%PROJECT_ROOT%.venv\Scripts\python.exe
set BACKEND_DIR=%PROJECT_ROOT%backend
set FRONTEND_DIR=%PROJECT_ROOT%frontend

echo ========================================
echo UI Extract ROI - Service Restart Script
echo ========================================

echo.
echo [Step 1] Killing backend (port %BACKEND_PORT%)...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :%BACKEND_PORT% ^| findstr LISTENING') do (
    echo Killing PID %%a
    taskkill /PID %%a /F >nul 2>&1
)

echo.
echo [Step 2] Killing frontend (port %FRONTEND_PORT%)...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :%FRONTEND_PORT% ^| findstr LISTENING') do (
    echo Killing PID %%a
    taskkill /PID %%a /F >nul 2>&1
)

echo.
echo [Step 3] Killing vite / node processes...
taskkill /IM node.exe /F >nul 2>&1

echo.
echo [Step 4] Killing standalone MQ consumer (consumer_main)...
REM consumer is a separate python.exe process; wmic picks commandlines
REM containing app.consumer_main and kills only those.
for /f "skip=1 tokens=1" %%a in ('wmic process where "name='python.exe' and commandline like '%%app.consumer_main%%'" get processid 2^>nul') do (
    if not "%%a"=="" (
        echo Killing consumer PID %%a
        taskkill /PID %%a /F >nul 2>&1
    )
)

echo.
echo [Step 5] Waiting for ports to release...
ping -n 3 127.0.0.1 >nul

echo.
echo [Step 6] Starting Backend Service (uvicorn)...
cd /d "%BACKEND_DIR%"
if exist "%VENV_PY%" (
    start "Backend" "%VENV_PY%" -m uvicorn app.main:app --host 0.0.0.0 --port %BACKEND_PORT%
    echo Backend started on http://localhost:%BACKEND_PORT%
) else (
    echo ERROR: venv not found at %VENV_PY%
    echo Please create venv first: cd "%PROJECT_ROOT%.%" ^&^& python -m venv .venv ^&^& pip install -r backend\requirements.txt
    pause
    exit /b 1
)

echo.
echo [Step 7] Starting Standalone MQ Consumer...
REM Wait briefly so backend finishes its MQ client init before the
REM consumer connects to RabbitMQ (avoids connection refused at startup).
ping -n 2 127.0.0.1 >nul
if exist "%VENV_PY%" (
    start "MQConsumer" "%VENV_PY%" -m app.consumer_main
    echo MQ consumer started (default 8 workers; tune via MQ_DETECT_WORKERS).
    echo Check 'MQConsumer' window for connection logs.
) else (
    echo ERROR: venv missing, MQ consumer NOT started.
)

echo.
echo [Step 8] Starting Frontend Service...
cd /d "%FRONTEND_DIR%"
if exist "node_modules" (
    REM Pipe npm/vite stdout+stderr into a log under data\frontend.log so the
    REM user can still inspect it after the window closes (or if it
    REM 'flash exits' due to a port-already-in-use error).
    set FRONTEND_LOG=%PROJECT_ROOT%data\frontend.log
    if not exist "%PROJECT_ROOT%data" mkdir "%PROJECT_ROOT%data"
    start "Frontend" /B cmd /c "npm run dev > "%FRONTEND_LOG%" 2>&1"
    echo Frontend launching... logs: %FRONTEND_LOG%
    echo Check the 'Frontend' console window for 'Local: http://localhost:%FRONTEND_PORT%'.
    echo If port already in use, vite will fail loudly (strictPort:true).
) else (
    echo WARNING: frontend\node_modules not found.
    echo Please run: cd "%FRONTEND_DIR%" ^&^& npm install
    pause
    exit /b 1
)

echo.
echo ========================================
echo All services started.
echo   Backend:    http://localhost:%BACKEND_PORT%
echo   Frontend:   http://localhost:%FRONTEND_PORT%
echo   MQConsumer: separate window titled 'MQConsumer'
echo Verify: RabbitMQ UI http://localhost:15672/ shows 2 connections
echo and 1 consumer on queue component.detect.queue.v2.
echo ========================================
pause
