@echo off
setlocal
cd /d "%~dp0"
title Spatial RAG - Active Report Verification

if not exist ".venv\Scripts\python.exe" (
  echo Please run SETUP_AND_RUN.bat first.
  pause
  exit /b 1
)

echo Checking known answers for the currently active report...
echo This may take a few minutes.
call ".venv\Scripts\python.exe" code\production_audit.py
if errorlevel 1 (
  echo.
  echo One or more checks require attention.
) else (
  echo.
  echo SUCCESS: All reference checks for the active report passed.
)
pause

