#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Start the app (Linux): the Python in .venv (made by ./install.sh), else python3. It prints its address
# (http://127.0.0.1:8190/ unless config.toml says otherwise); Ctrl+C stops it. Options are passed on (--config <file>).
cd "$(dirname "$0")"
PY=.venv/bin/python
[ -x "$PY" ] || PY=python3
exec "$PY" -m transapp "$@"
