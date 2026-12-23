@echo off
setlocal
title FreshGuard Acceptance Checks
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python is not on PATH.
  echo         Install Python 3.12 and tick "Add python.exe to PATH".
  exit /b 1
)

echo ============================================================
echo  FreshGuard end-to-end acceptance
echo  API       http://127.0.0.1:8000
echo  AI        http://127.0.0.1:8001
echo  Frontend  http://127.0.0.1:5173
echo.
echo  Read-only by default. Add --write to create/delete a food
echo  probe and ask one assistant question. Add --predict to run
echo  one image prediction (TensorFlow cold start is slow).
echo ============================================================
echo.

python scripts\acceptance.py %*
set "RC=%ERRORLEVEL%"

echo.
if "%RC%"=="0" (
  echo [OK] Every required check passed.
) else (
  echo [FAILED] One or more checks failed. Read the messages above.
  echo          Start the stack with start-all.cmd, then rerun.
)
exit /b %RC%
