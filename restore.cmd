@echo off
setlocal
title FreshGuard Restore
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python is not on PATH.
  echo         Install Python 3.12 and tick "Add python.exe to PATH".
  exit /b 1
)

echo ============================================================
echo  FreshGuard restore
echo.
echo  Default ^(safe^): extract the newest backup to backups\restore-*
echo  so you can inspect it. Nothing live is changed.
echo.
echo  In place ^(explicit^):  restore.cmd --in-place --confirm
echo  This replaces the live database, model files and reports.
echo  Stop the three FreshGuard windows first. A pre-restore
echo  backup is created automatically.
echo ============================================================
echo.

python scripts\restore.py %*
set "RC=%ERRORLEVEL%"

echo.
if "%RC%"=="0" (
  echo [OK] Restore finished and every checksum matched.
) else (
  echo [FAILED] Restore did not complete. Live data was not replaced
  echo          unless the messages above say otherwise.
)
exit /b %RC%
