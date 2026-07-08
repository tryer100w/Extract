@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

echo ============================================
echo    Restart Services Script
echo ============================================
echo.

echo [1/4] Stopping backend (Python)...
taskkill /F /IM python.exe >nul 2>&1
if %errorlevel%==0 (
    echo     Python processes killed
) else (
    echo     No Python processes found
)

echo [2/4] Stopping frontend (Node)...
taskkill /F /IM node.exe >nul 2>&1
if %errorlevel%==0 (
    echo     Node processes killed
) else (
    echo     No Node processes found
)

echo.
echo Waiting 3 seconds...
ping -n 4 -w 1000 127.0.0.1 >nul

echo.
echo [3/4] Starting backend (port 8000)...
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    echo     Starting backend...
    start "Backend" cmd /k "cd /d ""%~dp0backend"" && ..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload"
    echo     Backend started
) else (
    echo     ERROR: Python not found
    pause
    exit /b 1
)

echo.
echo Waiting 5 seconds...
ping -n 6 -w 1000 127.0.0.1 >nul

echo.
echo [4/4] Starting frontend (port 3000)...
cd /d "%~dp0frontend"
if %errorlevel%==0 (
    echo     Starting frontend...
    start "Frontend" cmd /k "npm run dev"
    echo     Frontend started
) else (
    echo     ERROR: Cannot cd to frontend dir
    pause
    exit /b 1
)

echo.
echo ============================================
echo    Services restarted!
echo ============================================
echo.
echo    Backend: http://localhost:8000
echo    Frontend: http://localhost:3000
echo.
echo    Wait for services to fully start
echo ============================================
echo.
pause