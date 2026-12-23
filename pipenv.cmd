@echo off
setlocal
rem Run Pipenv with the machine's base Python so it keeps working even after
rem a virtualenv has been activated. The root shell deliberately reuses the
rem backend virtualenv, which already contains Django and the API dependencies.
set "FRESHGUARD_BASE_PYTHON=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
set "PIPENV_CUSTOM_VENV_NAME=backend-VX9Ip7fE"
if exist "%FRESHGUARD_BASE_PYTHON%" (
  "%FRESHGUARD_BASE_PYTHON%" -m pipenv %*
) else (
  python -m pipenv %*
)
exit /b %errorlevel%
