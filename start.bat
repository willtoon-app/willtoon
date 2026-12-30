@echo off
rem SPDX-License-Identifier: AGPL-3.0-only
rem Start the app (Windows): the Python in .venv (made by install.bat), else py -3 / python. It prints its address
rem (http://127.0.0.1:8190/ unless config.toml says otherwise); close the window or Ctrl+C to stop it.
rem Options are passed on (--config <file>).
setlocal
cd /d "%~dp0"
rem Looking must not install a Python (install.bat says the same).
set PYTHON_MANAGER_AUTOMATIC_INSTALL=0
set PY=
if exist ".venv\Scripts\python.exe" set PY=".venv\Scripts\python.exe"
if not defined PY (
  where py >nul 2>nul
  if not errorlevel 1 set "PY=py -3"
)
if not defined PY set "PY=python"
rem without the app's packages (install.bat has not run, or not to its end): say so, in place of Python's own error text.
rem Any code but 0 counts: Python's install manager ends with a negative one when it has no Python ("if errorlevel 1" is false then)
%PY% -c "import tomllib, aiohttp" >nul 2>nul
if not "%errorlevel%"=="0" (
  echo The app is not installed yet: run install.bat first ^(it goes on where it stopped^), then start.bat again.
  pause
  exit /b 1
)
%PY% -m transapp %*
pause
