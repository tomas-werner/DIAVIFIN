@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Executer INSTALL_WINDOWS.bat. & pause & exit /b 1)
.venv\Scripts\python.exe -m backend.preflight --require-runtime
if errorlevel 1 (echo Diagnostic non concluant. & pause & exit /b 1)
echo DIAVIFIN - recette locale uniquement.
.venv\Scripts\python.exe -m backend.cloud_start
pause
