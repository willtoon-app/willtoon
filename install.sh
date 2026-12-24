#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# One click (Linux): every model, font and program file the app needs (checked by SHA-256, resumable) and the app's Python
# packages in .venv. Run it again at any time: what is there and right is kept. Options are passed on (see tools/install.py).
set -e
cd "$(dirname "$0")"
# The app's packages exist ready-made for Python 3.12, 3.13 and 3.14 (tools/install.py PY_MIN, PY_MAX).
fits() { "$1" -c 'import sys; sys.exit(not (3, 12) <= sys.version_info[:2] <= (3, 14))' 2>/dev/null; }
# Making .venv takes Python's own venv and ensurepip; Ubuntu and Debian keep ensurepip in a package of its own
# (python3.12-venv). So the first Python of the list that has both is taken. None has: the first one of the right version,
# and tools/install.py names the package it lacks before it downloads anything. A whole .venv (with its pip) needs neither.
WHOLE=0
if fits .venv/bin/python && .venv/bin/python -m pip --version >/dev/null 2>&1; then WHOLE=1; fi
PY=""
for c in python3.13 python3.12 python3.14 python3 python; do
  if command -v "$c" >/dev/null 2>&1 && fits "$c"; then
    if [ -z "$PY" ]; then PY="$c"; fi
    if [ "$WHOLE" = 1 ]; then break; fi
    if "$c" -c 'import venv, ensurepip' 2>/dev/null; then PY="$c"; break; fi
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.12, 3.13 or 3.14 is needed (an older or newer one does not work): https://www.python.org/downloads/"
  echo "  Ubuntu 24.04 and newer: sudo apt install python3 python3-venv"
  echo "  Ubuntu 22.04: sudo apt install software-properties-common && sudo add-apt-repository ppa:deadsnakes/ppa && sudo apt install python3.12 python3.12-venv"
  exit 1
fi
"$PY" tools/install.py --deps "$@"
# --start ran the app to its end; the hint would come after it exited, so it is skipped then
case " $* " in
  *" --start "*) ;;
  *)
    echo
    echo "Start the app: ./start.sh   then open http://127.0.0.1:8190/"
    ;;
esac
