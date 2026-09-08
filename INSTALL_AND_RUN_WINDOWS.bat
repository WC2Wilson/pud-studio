@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title PUD Studio 0.40 Professional Beta - Setup

where py >nul 2>nul
if errorlevel 1 (
  echo ERROR: Python 3 was not found. Install Python 3.11+ with the py launcher, then run this again.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating local PUD Studio environment...
  py -3 -m venv .venv || goto :fail
)

echo Installing/updating Pillow...
".venv\Scripts\python.exe" -m pip install --upgrade pip || goto :fail
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail

echo Starting PUD Studio 0.40 Professional Beta...
".venv\Scripts\python.exe" run_pudstudio.py %*
exit /b %errorlevel%

:fail
echo.
echo Setup failed. Review the error above.
pause
exit /b 1
