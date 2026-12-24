#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# One-line start on a fresh Linux machine: clone the app, then install everything and start it.
#   curl -fsSL https://raw.githubusercontent.com/willtoon-app/willtoon/main/bootstrap.sh | bash
# or, without trusting a pipe:  ./bootstrap.sh          (in a clone: installs and starts here)
# Nothing is installed system-wide and no sudo is used: what is missing is printed with the command that adds it.
set -e

# The repository to clone. Placeholder until the public repository exists.
REPO_URL="https://github.com/willtoon-app/willtoon.git"
DIR="${WILLTOON_DIR:-willtoon}"

say() { echo "$@"; }
have() { command -v "$1" >/dev/null 2>&1; }

missing=0
note() { say "  - $1"; missing=1; }
if ! have git; then note "git: sudo apt install git"; fi
# The same versions and the same list as install.sh, which takes the first Python that can make the app's .venv (Ubuntu and
# Debian keep ensurepip, which that needs, in a package of its own). A clone with a whole .venv needs no ensurepip.
fits() { "$1" -c 'import sys; sys.exit(not (3, 12) <= sys.version_info[:2] <= (3, 14))' 2>/dev/null; }
HERE="$DIR"
if [ -f "tools/install.py" ]; then HERE="."; fi
WHOLE=0
if fits "$HERE/.venv/bin/python" && "$HERE/.venv/bin/python" -m pip --version >/dev/null 2>&1; then WHOLE=1; fi
PY=""; GOOD=0
for c in python3.13 python3.12 python3.14 python3 python; do
  if have "$c" && fits "$c"; then
    if [ -z "$PY" ]; then PY="$c"; fi
    if [ "$WHOLE" = 1 ] || "$c" -c 'import venv, ensurepip' 2>/dev/null; then GOOD=1; break; fi
  fi
done
if [ -z "$PY" ]; then
  note "Python 3.12, 3.13 or 3.14 (an older or newer one does not work)"
  say "      Ubuntu 24.04 and newer: sudo apt install python3 python3-venv"
  say "      Ubuntu 22.04: sudo apt install software-properties-common && sudo add-apt-repository ppa:deadsnakes/ppa && sudo apt install python3.12 python3.12-venv"
elif [ "$GOOD" = 0 ]; then
  PKG="$("$PY" -c 'import sys; print("python%d.%d-venv" % sys.version_info[:2])')"
  note "$PKG, the part of $PY that makes the app's Python environment: sudo apt install $PKG"
fi
if [ "$missing" = 1 ]; then
  say "Nothing was changed. Install those, then run this script again."
  exit 1
fi

if [ -f "tools/install.py" ]; then
  say "Installing in the clone this script is in."
else
  if [ -d "$DIR/.git" ]; then
    say "Using the existing clone in ./$DIR"
  else
    say "Cloning into ./$DIR"
    git clone --depth 1 "$REPO_URL" "$DIR"
  fi
  cd "$DIR"
fi

say ""
say "Installing what the app needs (the text finder too); this downloads about 55 GB the first time."
exec ./install.sh --start
