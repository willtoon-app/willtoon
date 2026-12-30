#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Start the app (Linux): the Python in .venv (made by ./install.sh), else python3. It prints its address
# (http://127.0.0.1:8190/ unless config.toml says otherwise); Ctrl+C stops it. Options are passed on (--config <file>).
cd "$(dirname "$0")"
PY=.venv/bin/python
[ -x "$PY" ] || PY=python3
# without the app's packages (./install.sh has not run, or not to its end): say so, in place of Python's own error text
if ! "$PY" -c 'import tomllib, aiohttp' >/dev/null 2>&1; then
  echo "The app is not installed yet: run ./install.sh first (it goes on where it stopped), then ./start.sh again."
  exit 1
fi
exec "$PY" -m transapp "$@"
