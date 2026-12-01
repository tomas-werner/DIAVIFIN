@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Executer INSTALL_WINDOWS.bat. & pause & exit /b 1)
set DIAVIFIN_DEPLOYMENT_MODE=local
.venv\Scripts\python.exe -m backend.preflight --require-runtime
if errorlevel 1 (echo Diagnostic non concluant. & pause & exit /b 1)
echo DIAVIFIN RC23 - recette locale uniquement.
if not defined DIAVIFIN_PORT set DIAVIFIN_PORT=8080
echo http://127.0.0.1:%DIAVIFIN_PORT%/collaboration
.venv\Scripts\python.exe -m backend.server
pause
