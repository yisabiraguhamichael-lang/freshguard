@echo off
setlocal
title FreshGuard Launcher

echo Starting FreshGuard in two windows...
echo.

rem The backend launcher now supervises the AI service, so only the backend
rem and frontend need their own windows. Starting start-ai.cmd here as well
rem would cause a "port already in use" error on 8001.
start "FreshGuard Backend + AI" cmd /k call "%~dp0start-backend.cmd"

rem Wait for real readiness instead of a blind 2-second sleep. The backend may
rem still be running pipenv sync and migrations, and the AI service needs a
rem moment to bind port 8001. Up to ~180 seconds.
echo [WAIT] Checking Django :8000 and AI :8001 health (up to 180s)...
set /a WAITED=0
:WAIT_READY
powershell -NoProfile -Command "try { $a=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8001/health' -TimeoutSec 2; if ($a.StatusCode -ne 200) { exit 1 } } catch { exit 1 }; try { $t=New-Object Net.Sockets.TcpClient; $t.Connect('127.0.0.1',8000); $t.Close() } catch { exit 1 }; exit 0"
if not errorlevel 1 goto READY
set /a WAITED+=3
if %WAITED% GEQ 180 goto READY_TIMEOUT
ping -n 3 127.0.0.1 >nul 2>nul
goto WAIT_READY

:READY
echo [READY] Django and AI are up. Starting the frontend...
start "FreshGuard Frontend" cmd /k call "%~dp0start-frontend.cmd"
echo.
echo Backend   http://127.0.0.1:8000
echo AI        http://127.0.0.1:8001/health  (supervised by the backend)
echo Frontend  http://127.0.0.1:5173
echo.
echo The AI service restarts automatically if it exits while the backend runs.
echo Stopping the backend stops the AI service with it.
echo.
goto DONE

:READY_TIMEOUT
echo [WARN] Django/AI did not become healthy within 180 seconds.
echo        Check the "FreshGuard Backend + AI" window for errors.
echo        Starting the frontend anyway so you can see the status indicator.
start "FreshGuard Frontend" cmd /k call "%~dp0start-frontend.cmd"
echo.
echo Backend   http://127.0.0.1:8000
echo AI        http://127.0.0.1:8001/health  (NOT confirmed healthy)
echo Frontend  http://127.0.0.1:5173
echo.

:DONE
endlocal
