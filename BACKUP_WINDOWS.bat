@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Initialiser DIAVIFIN avant la sauvegarde. & pause & exit /b 1)
.venv\Scripts\python.exe -m backend.cloud_cli backup
pause
