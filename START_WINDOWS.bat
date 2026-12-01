@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Executer INSTALL_WINDOWS.bat. & pause & exit /b 1)
set DIAVIFIN_DEPLOYMENT_MODE=local
.venv\Scripts\python.exe -m backend.preflight --require-runtime
if errorlevel 1 (echo Diagnostic non concluant. & pause & exit /b 1)
echo DIAVIFIN RC32.5A-cloud1 - recette locale uniquement.
.venv\Scripts\python.exe -m backend.cloud_start
pause
