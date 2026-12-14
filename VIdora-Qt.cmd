@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  call setup.cmd
  if errorlevel 1 exit /b 1
)
".venv\Scripts\python.exe" -c "import PySide6.QtWidgets, qrcode" 2>nul
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip install PySide6-Essentials qrcode
  if errorlevel 1 (
    pause
    exit /b 1
  )
)
".venv\Scripts\python.exe" -c "import yt_dlp_ejs" 2>nul
if errorlevel 1 ".venv\Scripts\python.exe" -m pip install yt-dlp-ejs
start "" ".venv\Scripts\pythonw.exe" "%~dp0vidora_qt.py"
