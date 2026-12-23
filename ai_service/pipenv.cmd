@echo off
setlocal
rem Local shim for environments where `pipenv` is not on PATH or is shadowed by
rem an activated virtualenv. Always delegate to the machine's base Python.
set "FRESHGUARD_BASE_PYTHON=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist "%FRESHGUARD_BASE_PYTHON%" (
  "%FRESHGUARD_BASE_PYTHON%" -m pipenv %*
) else (
  python -m pipenv %*
)
exit /b %errorlevel%
