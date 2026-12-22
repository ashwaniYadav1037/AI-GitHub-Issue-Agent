@echo off
cd /d "%~dp0"
where python >nul 2>nul || (echo Install Python 3.12+ first. & pause & exit /b 1)
if not exist .venv\Scripts\python.exe python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt || (pause & exit /b 1)
set DEMO_MODE=1
echo Open http://127.0.0.1:8000
.venv\Scripts\python.exe app.py
pause
