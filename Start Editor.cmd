@echo off
rem Double-click to start the Wristmodes editor and open it in your browser.
rem Keep the window that opens; close it to stop the editor.
title Wristmodes editor
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The Python environment is missing. In this folder run:
  echo   python -m venv .venv
  echo   .venv\Scripts\python -m pip install -e ".[mcp]"
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m wristmodes.web.app --open %*
if errorlevel 1 pause
