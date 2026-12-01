@echo off
rem Double-click to start Churn404 (Windows). Requires Python 3 installed.
cd /d "%~dp0"
rem Read and write files as UTF-8 so names and symbols never break on Windows
set PYTHONUTF8=1
where python >nul 2>nul && (python launcher\launcher.py & goto end)
py -3 launcher\launcher.py
:end
pause
