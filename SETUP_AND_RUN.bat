@echo off
setlocal
cd /d "%~dp0"
title Spatial RAG - First Setup

echo ============================================================
echo  Spatial RAG Financial PDF Demo - First-Time Setup
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo ERROR: Python was not found.
  echo Install Python 3.10 or 3.11 from https://www.python.org/downloads/
  echo Select "Add Python to PATH" during installation, then try again.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] Creating a private Python environment...
  python -m venv .venv
  if errorlevel 1 goto :failed
) else (
  echo [1/3] Private Python environment already exists.
)

echo [2/3] Installing required libraries. This may take several minutes...
call ".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto :failed
call ".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :failed

echo [3/3] Starting the demo at http://localhost:8501
echo Keep this window open. Press Ctrl+C here when finished.
start "" "http://localhost:8501"
call ".venv\Scripts\python.exe" -m streamlit run code\app.py --server.port 8501
exit /b %errorlevel%

:failed
echo.
echo SETUP FAILED. Read the Troubleshooting section in README.md.
pause
exit /b 1

