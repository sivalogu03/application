@echo off
if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" "%~dp0dashboard.py" %*
) else (
  python "%~dp0dashboard.py" %*
)
