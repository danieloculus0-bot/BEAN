@echo off
title BEAN System Launcher
echo ===================================================
echo       Initializing BEAN Core Desktop...
echo ===================================================

:: Run from BEAN's own folder, so double-clicking works from anywhere.
cd /d "%~dp0"
set PYTHONPATH=%CD%

:: "call" is required: running another .bat without it never returns here.
call venv\Scripts\activate.bat

echo ...Launch python install\windows\bean_desktop.py...
echo ---------------------------------------------------
python install\windows\bean_desktop.py

:: Keep the window open if the app closes or crashes
echo ---------------------------------------------------
echo [INFO] BEAN Core process terminated.
pause
