@echo off
REM Save your BrickLink API codes on this computer, for live sold prices.
REM They go to your user folder, never into this one.
setlocal
cd /d "%~dp0"
title BrickLink API codes
if not exist ".venv\Scripts\python.exe" (
    echo  Run run.bat once first, then open this file again.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m brickonomy.bricklink_api
echo.
pause
