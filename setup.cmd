@echo off
setlocal
title FreshGuard Setup

cd /d "%~dp0"
if errorlevel 1 (
  echo [ERROR] Could not open the project folder.
  pause
  exit /b 1
)

echo ============================================================
echo  FreshGuard first-time setup
echo  This installs Python and Node dependencies, creates the
echo  SQLite schema and loads idempotent demo data.
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python is not on PATH. Install Python 3.12 first.
  pause
  exit /b 1
)

where node >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Node.js is not on PATH. Install Node.js 20 LTS first.
  pause
  exit /b 1
)

echo [1/5] Backend Python dependencies...
pushd "%~dp0backend"
python -m pipenv sync --dev
if errorlevel 1 (
  echo [ERROR] Backend dependency install failed.
  popd
  pause
  exit /b 1
)

echo.
echo [2/5] Database migrations...
python -m pipenv run python manage.py migrate --noinput
if errorlevel 1 (
  echo [ERROR] Migrations failed.
  popd
  pause
  exit /b 1
)

echo.
echo [3/5] Demo users, fridges, food and telemetry...
python -m pipenv run python manage.py seed_demo
if errorlevel 1 (
  echo [ERROR] Demo seed failed.
  popd
  pause
  exit /b 1
)
popd

echo.
echo [4/5] AI Python dependencies...
echo       TensorFlow is large; this step can take several minutes.
pushd "%~dp0ai_service"
python -m pipenv sync --dev
if errorlevel 1 (
  echo [ERROR] AI dependency install failed.
  popd
  pause
  exit /b 1
)
popd

echo.
echo [5/5] Frontend Node dependencies...
pushd "%~dp0frontend"
call npm install
if errorlevel 1 (
  echo [ERROR] npm install failed.
  popd
  pause
  exit /b 1
)
popd

echo.
echo ============================================================
echo  Setup complete.
echo.
echo  Start everything with:   start-all.cmd
echo  Or start one service:    start-backend.cmd
echo                           start-ai.cmd
echo                           start-frontend.cmd
echo.
echo  Dashboard  http://127.0.0.1:5173
echo  Login      admin / Admin12345!   or   demo / Demo12345!
echo ============================================================
echo.
pause
