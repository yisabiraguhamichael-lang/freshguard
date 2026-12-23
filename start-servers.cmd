@echo off
setlocal
title FreshGuard Backend + AI

echo Starting FreshGuard backend and AI service...
echo.

rem The backend launcher auto-starts the AI service. Starting start-ai.cmd
rem here as well would create a second listener on port 8001.
call "%~dp0start-backend.cmd" %*
exit /b %errorlevel%
