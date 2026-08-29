#!/usr/bin/env bash
# Build a standalone bundle with PyInstaller.
#   macOS -> dist/DJI RC Emulator.app
#   Linux -> dist/DJI RC Emulator/
#
# Optional environment variables (macOS only):
#   CODESIGN_IDENTITY   Developer ID to sign with, e.g. "Developer ID Application: You (TEAMID)"
#   ENTITLEMENTS_FILE   Entitlements plist — use packaging/entitlements.plist to request
#                       com.apple.developer.hid.virtual.device (see docs/MACOS_GAMEPAD.md)
set -euo pipefail

cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON_BIN:-python3}"
if [ -d ".venv" ]; then
    PYTHON_BIN=".venv/bin/python"
fi

"$PYTHON_BIN" -m pip install --upgrade pyinstaller
rm -rf build dist
"$PYTHON_BIN" -m PyInstaller DJI_RC_Emulator.spec --noconfirm

if [ "$(uname)" = "Darwin" ]; then
    echo
    echo "Built: dist/DJI RC Emulator.app"
    if [ -n "${ENTITLEMENTS_FILE:-}" ]; then
        echo "Signed with entitlements: $ENTITLEMENTS_FILE"
    else
        echo "No entitlements attached — the app runs as a stick visualiser."
        echo "See docs/MACOS_GAMEPAD.md to enable the virtual gamepad."
    fi
else
    echo "Built: dist/DJI RC Emulator/"
fi
