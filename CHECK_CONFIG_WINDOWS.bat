@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Executer INSTALL_WINDOWS.bat. & exit /b 1)
.venv\Scripts\python.exe -m backend.cloud_start --config-only
if errorlevel 1 exit /b 1
if /i "%~1"=="--check" .venv\Scripts\python.exe -m backend.cloud_start --check
exit /b %errorlevel%
