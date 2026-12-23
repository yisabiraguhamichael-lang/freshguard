@echo off
setlocal
title FreshGuard Backend

cd /d "%~dp0backend"
if errorlevel 1 (
  echo [ERROR] The backend folder was not found next to this script.
  exit /b 1
)

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python is not on PATH.
  echo         Install Python 3.12 and tick "Add python.exe to PATH".
  exit /b 1
)

rem Repeated restarts can leave Django/FastAPI processes holding these ports.
rem Clear only listeners on our own ports before starting a fresh pair.
echo [SETUP] Clearing stale FreshGuard services on ports 8000 and 8001...
for %%P in (8000 8001) do (
  for /f "tokens=5" %%I in ('netstat -ano ^| findstr ":%%P" ^| findstr "LISTENING"') do (
    taskkill /PID %%I /F >nul 2>nul
  )
)
ping -n 2 127.0.0.1 >nul 2>nul

python -m pipenv --venv >nul 2>nul
if errorlevel 1 (
  echo [SETUP] No backend virtualenv found. Installing dependencies...
  python -m pipenv sync --dev
  if errorlevel 1 (
    echo [ERROR] Dependency installation failed.
    exit /b 1
  )
)

echo [SETUP] Applying database migrations...
python -m pipenv run python manage.py migrate --noinput
if errorlevel 1 (
  echo [ERROR] Migrations failed.
  exit /b 1
)

echo.
echo ============================================================
echo  FreshGuard API   http://127.0.0.1:8000
echo  AI service       http://127.0.0.1:8001/health  (auto-started)
echo  Service index    http://127.0.0.1:8000/
echo  Django admin     http://127.0.0.1:8000/admin/
echo  Demo login       admin / Admin12345!   or   demo / Demo12345!
echo  Press Ctrl+C to stop both services.
echo ============================================================
echo.

python -m pipenv run python manage.py runserver 127.0.0.1:8000
exit /b %errorlevel%
