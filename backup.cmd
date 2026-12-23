@echo off
setlocal
title FreshGuard Backup
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python is not on PATH.
  echo         Install Python 3.12 and tick "Add python.exe to PATH".
  exit /b 1
)

echo ============================================================
echo  FreshGuard backup
echo  Creates a timestamped, checksum-verified archive in backups\
echo  containing the active database (PostgreSQL pg_dump by default),
echo  AI model files and reports.
echo.
echo  The API can keep running during a backup: PostgreSQL is exported
echo  with pg_dump; SQLite mode uses the online backup API.
echo ============================================================
echo.

python scripts\backup.py %*
set "RC=%ERRORLEVEL%"

echo.
if "%RC%"=="0" (
  echo [OK] Backup complete and verified.
  echo      Restore safely with:  restore.cmd
) else (
  echo [FAILED] Backup did not complete.
)
exit /b %RC%
