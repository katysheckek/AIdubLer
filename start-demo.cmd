@echo off
cd /d "%~dp0"
if exist "work\locked-venv\Scripts\python.exe" (
    "work\locked-venv\Scripts\python.exe" app.py
) else if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" app.py
) else (
    uv run --locked python app.py
)
if errorlevel 1 pause
