@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Installer les dependances via INSTALL_WINDOWS.bat.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m backend.cloud_cli mfa enroll
if errorlevel 1 echo Enrolement non termine. Verifier le message.
pause
