@echo off
setlocal
title FreshGuard Frontend

cd /d "%~dp0frontend"
if errorlevel 1 (
  echo [ERROR] The frontend folder was not found next to this script.
  exit /b 1
)

where node >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Node.js is not on PATH.
  echo         Install Node.js 20 LTS from https://nodejs.org and reopen this window.
  exit /b 1
)

where npm >nul 2>nul
if errorlevel 1 (
  echo [ERROR] npm is not on PATH. Reinstall Node.js with npm included.
  exit /b 1
)

if not exist "node_modules\" (
  echo [SETUP] node_modules is missing. Installing frontend dependencies...
  call npm install
  if errorlevel 1 (
    echo [ERROR] npm install failed.
    exit /b 1
  )
)

echo.
echo ============================================================
echo  FreshGuard dashboard   http://127.0.0.1:5173
echo  Demo login            admin / Admin12345!   or   demo / Demo12345!
echo.
echo  The Django API must be running on 127.0.0.1:8000.
echo  The AI service on 127.0.0.1:8001 is optional except for AI Insights.
echo  Press Ctrl+C to stop.
echo ============================================================
echo.

call npm run dev
exit /b %errorlevel%
