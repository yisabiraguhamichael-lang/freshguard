@echo off
setlocal
title FreshGuard Continued Training

rem Continue training the champion on all images in the current class folders.
rem This stops the WHOLE supervised stack first (Django,
rem AI and the Vite frontend): TensorFlow needs about 1 GB of commit charge and
rem this host has no page file, so even a leftover frontend can make the import
rem fail with MemoryError.

cd /d "%~dp0ai_service"
if errorlevel 1 (
  echo [ERROR] ai_service folder was not found next to this script.
  exit /b 1
)

echo [SETUP] Stopping FreshGuard services on ports 8000, 8001 and 5173...
for %%P in (8000 8001 5173) do (
  for /f "tokens=5" %%I in ('netstat -ano ^| findstr ":%%P" ^| findstr "LISTENING"') do (
    taskkill /PID %%I /F >nul 2>nul
  )
)
ping -n 2 127.0.0.1 >nul 2>nul

rem Keep TensorFlow inside a small, deterministic thread budget.
set TF_ENABLE_ONEDNN_OPTS=0
set TF_NUM_INTRAOP_THREADS=1
set TF_NUM_INTEROP_THREADS=1
set OMP_NUM_THREADS=1
set TF_CPP_MIN_LOG_LEVEL=2

set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PY%" set "PY=python"

echo.
echo [TRAIN] Continued training all 56 classes (6 epochs, batch size 2)...
"%PY%" -m pipenv run python continue_training.py --dataset-dir ".dataset_training_compatible\train" --epochs 6 --batch-size 2 %*
set TRAIN_EXIT=%errorlevel%

echo.
echo [RESTART] Bringing the FreshGuard stack back up...
cd /d "%~dp0"
call start-all.cmd

echo.
if "%TRAIN_EXIT%"=="0" (
  echo [DONE] Continued training finished and the champion was promoted.
) else (
  echo [DONE] Continued training exited with code %TRAIN_EXIT%. Check ai_service\results\continue_training_report.json.
)
endlocal
exit /b %TRAIN_EXIT%
