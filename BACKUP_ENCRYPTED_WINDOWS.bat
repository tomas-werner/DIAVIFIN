@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Executer INSTALL_WINDOWS.bat. & pause & exit /b 1)
if "%~1"=="" (echo Usage: BACKUP_ENCRYPTED_WINDOWS.bat "C:\chemin\nouvelle_sauvegarde.dfb" & pause & exit /b 1)
set DIAVIFIN_DEPLOYMENT_MODE=local
if defined DIAVIFIN_DATABASE_URL (echo Source personnalisee: utiliser la commande Python documentee. & exit /b 1)
.venv\Scripts\python.exe -m backend.cloud_cli encrypted_backup seal --source data\collaboration.sqlite3 --destination "%~1"
