@echo off
rem Double-click to start Churn404 (Windows). Requires Python 3 installed.
cd /d "%~dp0"
where python >nul 2>nul && (python launcher\launcher.py & goto end)
py -3 launcher\launcher.py
:end
pause
