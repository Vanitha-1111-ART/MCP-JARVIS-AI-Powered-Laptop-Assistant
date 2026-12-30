@echo off
REM Auto-start the JARVIS web dashboard on Windows.
cd /d "%~dp0"
if defined JARVIS_PYTHON (
    "%JARVIS_PYTHON%" app.py
) else if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" app.py
) else (
    python app.py
)
