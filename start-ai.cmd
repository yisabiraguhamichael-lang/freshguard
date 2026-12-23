@echo off
setlocal
title FreshGuard AI Service

cd /d "%~dp0ai_service"
if errorlevel 1 (
  echo [ERROR] The ai_service folder was not found next to this script.
  exit /b 1
)

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python is not on PATH.
  echo         Install Python 3.12 and tick "Add python.exe to PATH".
  exit /b 1
)

rem Clear an earlier AI service so a manual start cannot leave two on port 8001.
echo [SETUP] Clearing stale AI service on port 8001...
for /f "tokens=5" %%I in ('netstat -ano ^| findstr ":8001" ^| findstr "LISTENING"') do (
  taskkill /PID %%I /F >nul 2>nul
)
ping -n 2 127.0.0.1 >nul 2>nul

python -m pipenv --venv >nul 2>nul
if errorlevel 1 (
  echo [SETUP] No AI virtualenv found. Installing dependencies...
  echo         TensorFlow is large; this can take several minutes.
  python -m pipenv sync --dev
  if errorlevel 1 (
    echo [ERROR] Dependency installation failed.
    exit /b 1
  )
)

rem Keep TensorFlow inside the CPU/RAM budget of a small machine.
if not defined TF_ENABLE_ONEDNN_OPTS set "TF_ENABLE_ONEDNN_OPTS=0"
if not defined TF_NUM_INTRAOP_THREADS set "TF_NUM_INTRAOP_THREADS=1"
if not defined TF_NUM_INTEROP_THREADS set "TF_NUM_INTEROP_THREADS=1"
if not defined OMP_NUM_THREADS set "OMP_NUM_THREADS=1"

echo.
echo ============================================================
echo  FreshGuard AI service   http://127.0.0.1:8001
echo  Health check            http://127.0.0.1:8001/health
echo  Interactive docs        http://127.0.0.1:8001/docs
echo  Benchmark metrics       http://127.0.0.1:8001/metrics
echo.
echo  TensorFlow loads on the first /predict request.
echo  /health, /metrics and /results stay available without it.
echo  Press Ctrl+C to stop.
echo ============================================================
echo.

python -m pipenv run python api.py
exit /b %errorlevel%
