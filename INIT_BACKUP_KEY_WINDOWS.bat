@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Executer INSTALL_WINDOWS.bat. & pause & exit /b 1)
set DIAVIFIN_DEPLOYMENT_MODE=local
.venv\Scripts\python.exe -m backend.cloud_cli encrypted_backup init-key
if errorlevel 1 (echo Echec ou cle deja existante. Ne pas supprimer la cle. & pause & exit /b 1)
echo Conserver une copie protegee et distincte de la cle du coffre.
pause
