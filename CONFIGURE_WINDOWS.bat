@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Executer INSTALL_WINDOWS.bat. & exit /b 1)
set "PROFILE=%~1"
if not defined PROFILE set "PROFILE=local"
.venv\Scripts\python.exe -m backend.configure_env --profile "%PROFILE%"
exit /b %errorlevel%
