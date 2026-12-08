@echo off
chcp 65001 >nul
cd /d "%~dp0"
title RAG Workbench Lite
if not exist "runtime\python.exe" (
  echo [ERROR] runtime\python.exe not found. Please extract the full package again.
  pause
  exit /b 1
)
echo.
echo   RAG Workbench Lite
echo   The address is printed below once the service is ready.
echo   Close this window to stop the service.
echo.
"runtime\python.exe" -I -B app.py
if errorlevel 1 (
  echo.
  echo [ERROR] The service exited unexpectedly. See messages above.
  pause
)
