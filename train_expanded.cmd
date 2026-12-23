@echo off
setlocal
title FreshGuard Expanded-Class Training

rem Retrain the champion on EVERY dataset you added: the original 36 food
rem classes plus the new food folders (bread, butter, cheese, chicken, eggs,
rem fish, milk, peppers, strawberry, yogurt). This is a full retrain because
rem the output layer grows; training starts from cached ImageNet weights.
rem
rem TensorFlow needs about 1 GB of commit charge. This host has no page file,
rem so close browsers/editors first. All three FreshGuard ports are stopped.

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

set TF_ENABLE_ONEDNN_OPTS=0
set TF_NUM_INTRAOP_THREADS=1
set TF_NUM_INTEROP_THREADS=1
set OMP_NUM_THREADS=1
set TF_CPP_MIN_LOG_LEVEL=2

set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PY%" set "PY=python"

rem Parse our own --skip-prepare flag; forward everything else to train.py.
set "TRAIN_ARGS="
set "SKIP_PREPARE=0"
:parse_args
if "%~1"=="" goto parsed_args
if /i "%~1"=="--skip-prepare" (
  set "SKIP_PREPARE=1"
) else (
  set "TRAIN_ARGS=%TRAIN_ARGS% %~1"
)
shift
goto parse_args
:parsed_args

if "%SKIP_PREPARE%"=="1" (
  echo [PREP] Reusing prepared images in ai_service\.dataset_expanded\train.
) else (
  echo [PREP] Merging original + newly added images into 46 trained classes...
  "%PY%" prepare_expanded_dataset.py
  if errorlevel 1 (
    echo [ERROR] Dataset preparation failed. Nothing was trained.
    exit /b 1
  )
)

for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "STAMP=%%i"
set "BACKUP=%~dp0ai_service\models\backup_pre_expand_%STAMP%"
mkdir "%BACKUP%" >nul 2>nul
for %%F in (champion_model.keras champion_metadata.json class_names.json) do (
  if exist "%~dp0ai_service\models\%%F" copy /Y "%~dp0ai_service\models\%%F" "%BACKUP%\%%F" >nul 2>nul
)
echo [BACKUP] Previous champion copied to %BACKUP%

echo.
echo [TRAIN] Full 46-class MobileNetV2 retrain (batch 2, 128px, balanced classes)...
"%PY%" -m pipenv run python train.py ^
  --dataset-dir ".dataset_expanded\train" ^
  --models mobilenet_v2 ^
  --epochs 6 ^
  --fine-tune-epochs 1 ^
  --fine-tune-layers 10 ^
  --batch-size 2 ^
  --image-size 128 ^
  --class-weights balanced ^
  --seed 42 ^
  --patience 2 ^
  --verbose 1 %TRAIN_ARGS%
set TRAIN_EXIT=%errorlevel%

echo.
echo [RESTART] Bringing the FreshGuard stack back up...
cd /d "%~dp0"
call start-all.cmd

echo.
if "%TRAIN_EXIT%"=="0" (
  echo [DONE] Expanded champion trained. The AI page now lists all trained classes.
) else (
  echo [DONE] Training exited with code %TRAIN_EXIT%. Previous champion is in %BACKUP%.
)
endlocal
exit /b %TRAIN_EXIT%
