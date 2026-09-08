@echo off
setlocal
cd /d "%~dp0"
title PUD Studio 0.40 Professional Beta
where py >nul 2>nul
if not errorlevel 1 (
    py -3 run_pudstudio.py %*
) else (
    python run_pudstudio.py %*
)
if errorlevel 1 (
    echo.
    echo PUD Studio exited with an error.
    echo Check %%USERPROFILE%%\.pudstudio\logs for a crash report if one was created.
    pause
)
endlocal
