@echo off
cd /d "%~dp0"
if "%~2"=="" (echo Usage: RESTORE_COPY_WINDOWS.bat "sauvegarde.sqlite3" "nouvelle_base_recette.sqlite3" & exit /b 1)
if not exist .venv\Scripts\python.exe (echo Executer START_WINDOWS.bat pour preparer les dependances. & exit /b 1)
.venv\Scripts\python.exe -m backend.restore_copy --source "%~1" --destination "%~2"
exit /b %errorlevel%
