@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Initialiser le projet avec START_WINDOWS.bat puis fermer le serveur. & pause & exit /b 1)
.venv\Scripts\python.exe -m backend.cloud_cli archive_key
if errorlevel 1 (echo La cle n'a pas ete creee. Ne pas supprimer une cle existante. & pause & exit /b 1)
echo Conserver une copie protegee de la cle separee de la base et de Git.
pause
