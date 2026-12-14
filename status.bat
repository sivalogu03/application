@echo off
if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" "%~dp0autopilot.py" status %*
) else (
  python "%~dp0autopilot.py" status %*
)
