@echo off
cd /d "%~dp0"
where python >nul 2>nul || (echo Installer Python 3.11 ou 3.12. & pause & exit /b 1)
if not exist .venv\Scripts\python.exe python -m venv .venv
if errorlevel 1 (pause & exit /b 1)
.venv\Scripts\python.exe -m pip install -r backend\requirements-cloud.txt
if errorlevel 1 (pause & exit /b 1)
call CONFIGURE_WINDOWS.bat "%~1"
if errorlevel 1 (pause & exit /b 1)
.venv\Scripts\python.exe -m backend.preflight --require-runtime
if errorlevel 1 echo Completer les prerequis avant de demarrer.
pause
