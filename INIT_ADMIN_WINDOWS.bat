@echo off
cd /d "%~dp0"
where python >nul 2>nul || (echo Installer Python 3.11 ou 3.12 puis reessayer. & pause & exit /b 1)
if not exist .venv\Scripts\python.exe python -m venv .venv
if errorlevel 1 (pause & exit /b 1)
.venv\Scripts\python.exe -m pip install -r backend\requirements-cloud.txt
if errorlevel 1 (pause & exit /b 1)
.venv\Scripts\python.exe -m backend.cloud_cli collaboration init-admin --login admin --name "Administrateur DIAVIFIN"
pause
