@echo off
setlocal
title FreshGuard Full Model Training

cd /d "%~dp0ai_service"
if errorlevel 1 (
  echo [ERROR] The ai_service folder was not found next to this script.
  exit /b 1
)

echo ============================================================
echo  FreshGuard full retrain - all classes in .dataset_resized\train
echo.
echo  Trains a compact MobileNetV2 on every usable image so the
echo  model recognises every class folder found in the prepared train folder.
echo  Uses the already-cached 224px ImageNet weights at 128px input,
echo  so no download is needed. Memory-safe for a 2-CPU / low-RAM
echo  Windows host (~25-45 minutes). Press Ctrl+C to abort.
echo ============================================================
echo.

rem Free the ~1-1.5 GB TensorFlow commit charge used by the running services.
echo [SETUP] Stopping FreshGuard services on ports 8000 and 8001...
for %%P in (8000 8001) do (
  for /f "tokens=5" %%I in ('netstat -ano ^| findstr ":%%P" ^| findstr "LISTENING"') do (
    taskkill /PID %%I /F >nul 2>nul
  )
)
ping -n 2 127.0.0.1 >nul 2>nul

rem Keep TensorFlow inside the CPU/RAM budget of this host.
set "TF_ENABLE_ONEDNN_OPTS=0"
set "TF_NUM_INTRAOP_THREADS=1"
set "TF_NUM_INTEROP_THREADS=1"
set "OMP_NUM_THREADS=1"
set "TF_CPP_MIN_LOG_LEVEL=2"

set "STAMP=%DATE:/=-%_%TIME::=-%"
set "STAMP=%STAMP: =0%"
if not exist "%~dp0backups" mkdir "%~dp0backups"
if exist "models\champion_model.keras" (
  echo [SETUP] Backing up the current champion to backups\%STAMP% ...
  mkdir "%~dp0backups\%STAMP%" 2>nul
  copy /Y "models\champion_model.keras" "%~dp0backups\%STAMP%\" >nul
  copy /Y "models\class_names.json" "%~dp0backups\%STAMP%\" >nul
  copy /Y "models\champion_metadata.json" "%~dp0backups\%STAMP%\" >nul
  copy /Y "results\benchmark_report.json" "%~dp0backups\%STAMP%\" >nul
)

echo.
echo [1/3] Preparing a resized dataset copy (prevents TensorFlow OOM on huge images)...
python -m pipenv run python prepare_dataset.py
if errorlevel 1 (
  echo [ERROR] Dataset preparation failed.
  exit /b 1
)

echo.
echo [2/3] Checking the deduplicated dataset...
python -m pipenv run python train.py --dry-run --dataset-dir ".dataset_resized\train" --models mobilenet_v2 --batch-size 2 --image-size 128
if errorlevel 1 (
  echo [ERROR] Dataset check failed.
  exit /b 1
)

echo.
set "WEIGHTS=%USERPROFILE%\.keras\models\mobilenet_v2_weights_tf_dim_ordering_tf_kernels_1.0_224_no_top.h5"
if not exist "%WEIGHTS%" (
  echo [ERROR] Cached MobileNetV2 weights were not found at:
  echo         %WEIGHTS%
  echo         Training needs them because the network is blocked.
  exit /b 1
)

echo [3/3] Training MobileNetV2 on all images (memory-safe profile)...
python -m pipenv run python train.py ^
  --models mobilenet_v2 ^
  --dataset-dir ".dataset_resized\train" ^
  --weights-path "%WEIGHTS%" ^
  --image-size 128 ^
  --batch-size 2 ^
  --epochs 10 ^
  --fine-tune-epochs 0 ^
  --patience 3 ^
  --learning-rate 0.001 ^
  --optimizer sgd ^
  --skip-image-validation ^
  --seed 42
if errorlevel 1 (
  echo [ERROR] Training failed. The previous champion was backed up.
  exit /b 1
)

echo.
echo ============================================================
echo  Training complete.
echo  Next steps:
echo    1. start-all.cmd
echo    2. cd ai_service ^&^& python -m pipenv run python calibrate_probe.py
echo    3. Update the thresholds in api.py from that summary if needed.
echo ============================================================
