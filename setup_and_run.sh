#!/usr/bin/env bash
# DJI RC Emulator — macOS / Linux launcher.
# Creates a virtual environment on first run, installs dependencies, starts the app.
set -euo pipefail

cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON_BIN:-python3}"
VENV_DIR=".venv"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    echo "Python 3 not found. Install it from https://www.python.org/downloads/"
    exit 1
fi

if [ ! -e "$VENV_DIR/.installed" ]; then
    echo "Creating virtual environment..."
    "$PYTHON_BIN" -m venv "$VENV_DIR"
    "$VENV_DIR/bin/python" -m pip install --upgrade pip
    "$VENV_DIR/bin/python" -m pip install -r requirements.txt
    touch "$VENV_DIR/.installed"    # only reached when the install succeeded
fi

# libusb is required to talk to smart controllers over USB bulk.
if [ "$(uname)" = "Darwin" ] && ! [ -e /opt/homebrew/lib/libusb-1.0.dylib ] \
   && ! [ -e /usr/local/lib/libusb-1.0.dylib ]; then
    echo "Note: system libusb not found — using the copy bundled with the libusb package."
    echo "      If USB detection fails, run: brew install libusb"
fi

exec "$VENV_DIR/bin/python" main.py "$@"
