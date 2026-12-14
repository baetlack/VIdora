@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" python -m venv .venv
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install --upgrade yt-dlp
if errorlevel 1 goto fail
exit /b 0
:fail
pause
exit /b 1
