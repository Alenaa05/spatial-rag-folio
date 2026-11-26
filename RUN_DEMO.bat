@echo off
setlocal
cd /d "%~dp0"
title Spatial RAG Demo

if not exist ".venv\Scripts\python.exe" (
  echo First-time setup has not been completed.
  echo Starting SETUP_AND_RUN.bat instead...
  call SETUP_AND_RUN.bat
  exit /b %errorlevel%
)

echo Starting Spatial RAG at http://localhost:8501
echo Keep this window open. Press Ctrl+C here when finished.
start "" "http://localhost:8501"
call ".venv\Scripts\python.exe" -m streamlit run code\app.py --server.port 8501

