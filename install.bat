@echo off
rem SPDX-License-Identifier: AGPL-3.0-only
rem One click (Windows): every model, font and program file the app needs (checked by SHA-256, resumable) and the app's
rem Python packages in .venv. Run it again at any time: what is there and right is kept. Options are passed on.
setlocal
cd /d "%~dp0"
rem The app's packages exist ready-made for Python 3.12, 3.13 and 3.14 (tools/install.py PY_MIN, PY_MAX). "py -3" alone
rem would take the newest one there is, so the three are asked for by name first. Looking must not install a Python.
set PYTHON_MANAGER_AUTOMATIC_INSTALL=0
set PY=
for %%V in (3.13 3.12 3.14 3) do (
  if not defined PY py -%%V -c "import sys; sys.exit(not (3, 12) <= sys.version_info[:2] <= (3, 14))" >nul 2>nul && set "PY=py -%%V"
)
if not defined PY (
  where python >nul 2>nul && python -c "import sys; sys.exit(not (3, 12) <= sys.version_info[:2] <= (3, 14))" >nul 2>nul && set PY=python
)
if not defined PY (
  echo Python 3.12, 3.13 or 3.14 is needed ^(an older or newer one does not work^):
  echo winget install --id Python.Python.3.13    or https://www.python.org/downloads/windows/
  pause
  exit /b 1
)
%PY% tools\install.py --deps %*
echo %* | findstr /i /c:"--start" >nul
if errorlevel 1 (
  echo.
  echo Start the app: start.bat   then open http://127.0.0.1:8190/
  pause
)
