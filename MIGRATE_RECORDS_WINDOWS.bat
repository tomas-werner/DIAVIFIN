@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Installer le projet avec START_WINDOWS.bat puis arreter le serveur. & pause & exit /b 1)
echo Arreter le serveur et sauvegarder la base V0.3b avant de migrer.
echo Verifier DIAVIFIN_DATABASE_URL et le chemin data\collaboration.sqlite3.
choice /M "Sauvegarde verifiee et serveur arrete, continuer"
if errorlevel 2 exit /b 0
.venv\Scripts\python.exe -m backend.cloud_cli migrate_records --apply
if errorlevel 1 (echo Erreur: ne pas ecraser les donnees. & pause & exit /b 1)
.venv\Scripts\python.exe -m backend.cloud_cli migrate_records
pause
