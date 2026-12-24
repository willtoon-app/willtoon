@echo off
rem SPDX-License-Identifier: AGPL-3.0-only
rem Start the app (Windows): the Python in .venv (made by install.bat), else py -3 / python. It prints its address
rem (http://127.0.0.1:8190/ unless config.toml says otherwise); close the window or Ctrl+C to stop it.
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m transapp %*
) else (
  where py >nul 2>nul && (py -3 -m transapp %*) || (python -m transapp %*)
)
pause
