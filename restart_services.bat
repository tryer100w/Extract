@echo off
REM IMPORTANT: Keep this file pure ASCII. cmd.exe interprets bat files by
REM the system OEM codepage (often GBK on Chinese Windows) and any non-ASCII
REM REM/echo line may shift the next line's first bytes, breaking parsing.
REM Use English-only comments in this file.

chcp 65001 >nul
setlocal enabledelayedexpansion

REM ============== Multi-backend configuration ==============
REM Launch N uvicorn workers on consecutive ports. Nginx / Vite reverse-proxy
REM load-balances across them. CPU-bound model inference is still serial per
REM instance, so parallelism comes from running multiple processes.
set BACKEND_COUNT=3
set BACKEND_PORT=8018
set FRONTEND_PORT=5173
set PROJECT_ROOT=%~dp0
set PY_EXE=%PROJECT_ROOT%.venv\Scripts\python.exe

echo ========================================
echo UI Extract ROI - Service Restart Script
echo ========================================
echo Will start %BACKEND_COUNT% backend instances on ports:
set /a LAST_PORT=%BACKEND_PORT%+%BACKEND_COUNT%-1
echo    %BACKEND_PORT% ~ %LAST_PORT%

echo.
echo [Step 1] Killing processes on backend ports %BACKEND_PORT%-%LAST_PORT%...
set /a IDX=0
:LOOP_KILL_BACKEND
if %IDX% GEQ %BACKEND_COUNT% goto END_KILL_BACKEND
set /a CUR_PORT=%BACKEND_PORT%+%IDX%
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :!CUR_PORT! ^| findstr LISTENING') do (
    echo Killing process PID: %%a on port !CUR_PORT!
    taskkill /PID %%a /F >nul 2>&1
)
set /a IDX+=1
goto LOOP_KILL_BACKEND
:END_KILL_BACKEND

echo.
echo [Step 2] Killing processes on port %FRONTEND_PORT% (Frontend)...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :%FRONTEND_PORT% ^| findstr LISTENING') do (
    echo Killing process PID: %%a
    taskkill /PID %%a /F >nul 2>&1
)

echo.
echo [Step 3] Killing uvicorn processes on backend ports (preserve MQ consumer)...
set /a IDX=0
:LOOP_KILL_UVI
if %IDX% GEQ %BACKEND_COUNT% goto END_KILL_UVI
set /a CUR_PORT=%BACKEND_PORT%+%IDX%
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :!CUR_PORT! ^| findstr LISTENING') do (
    echo Killing PID %%a (uvicorn on :!CUR_PORT!)
    taskkill /PID %%a /F >nul 2>&1
)
set /a IDX+=1
goto LOOP_KILL_UVI
:END_KILL_UVI

echo.
echo [Step 4] Killing vite/node processes...
taskkill /IM node.exe /F >nul 2>&1

echo.
echo [Step 5] Waiting for ports to release...
ping -n 3 127.0.0.1 >nul

echo.
if not exist "%PY_EXE%" (
    echo ERROR: Virtual environment not found at %PY_EXE%
    echo Please run setup to create the venv first.
    pause
    exit /b 1
)

echo [Step 6] Starting %BACKEND_COUNT% Backend Service instances...
REM Do NOT add --reload: watchdog watches .py files under backend/app/
REM and auto-restarting the process tree would also kill the standalone
REM MQ consumer process, causing RabbitMQ queue to accumulate.
REM Use absolute path for python.exe and /D to pin each worker's cwd.
set /a IDX=0
:LOOP_START_BACKEND
if %IDX% GEQ %BACKEND_COUNT% goto END_START_BACKEND
set /a CUR_PORT=%BACKEND_PORT%+%IDX%
start "Backend-!CUR_PORT!" /D "%PROJECT_ROOT%backend" "%PY_EXE%" -m uvicorn app.main:app --host 0.0.0.0 --port !CUR_PORT!
echo    Backend instance started on port !CUR_PORT! (window title: Backend-!CUR_PORT!)
set /a IDX+=1
ping -n 2 127.0.0.1 >nul
goto LOOP_START_BACKEND
:END_START_BACKEND

echo.
echo [Step 7] Starting MQ Consumer...
REM Only one MQ consumer process; workers inside it grab tasks from the queue.
start "MQConsumer" /D "%PROJECT_ROOT%backend" "%PY_EXE%" -m app.consumer_main
echo    MQ Consumer service started

echo.
echo [Step 8] Starting Frontend Service (Vite dev)...
if exist "%PROJECT_ROOT%frontend\node_modules" (
    start "Frontend" /D "%PROJECT_ROOT%frontend" cmd /c "npm run dev"
    echo    Frontend service starting on port %FRONTEND_PORT% (window title: Frontend)
) else (
    echo WARNING: Frontend node_modules not found.
    echo Please run: cd "%PROJECT_ROOT%frontend" ^&^& npm install
    pause
    exit /b 1
)

echo.
echo ========================================
echo Services restart complete!
echo Backends:   http://localhost:%BACKEND_PORT% ~ http://localhost:%LAST_PORT%  (%BACKEND_COUNT% instances)
echo Frontend:   http://localhost:%FRONTEND_PORT%
echo MQConsumer: separate window titled 'MQConsumer'
echo Nginx upstream will load-balance /api/ requests across all backends.
echo ========================================
pause
