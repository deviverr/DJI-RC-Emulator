#!/usr/bin/env bash
# Build a standalone bundle with PyInstaller.
#   macOS -> dist/DJI RC Emulator.app
#   Linux -> dist/DJI RC Emulator/
#
# Optional environment variables (macOS only):
#   CODESIGN_IDENTITY   Signing identity, e.g. "Developer ID Application: You (TEAMID)"
#   ENTITLEMENTS_FILE   Entitlements plist, normally packaging/entitlements.plist
#
# To ship the virtual gamepad the bundle needs all three of:
#   - the com.apple.developer.hid.virtual.device entitlement (Apple-granted)
#   - a provisioning profile carrying it, at packaging/embedded.provisionprofile
#   - a real signing identity
# See docs/MACOS_GAMEPAD.md.
set -euo pipefail

cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON_BIN:-python3}"
if [ -d ".venv" ]; then
    PYTHON_BIN=".venv/bin/python"
fi

"$PYTHON_BIN" -m pip install --upgrade pyinstaller
rm -rf build dist
"$PYTHON_BIN" -m PyInstaller DJI_RC_Emulator.spec --noconfirm

if [ "$(uname)" != "Darwin" ]; then
    echo
    echo "Built: dist/DJI RC Emulator/"
    exit 0
fi

APP="dist/DJI RC Emulator.app"
PROFILE="packaging/embedded.provisionprofile"

# A managed entitlement is only honoured when a matching provisioning profile is
# embedded in the bundle, so embed it and re-sign over PyInstaller's signature.
if [ -f "$PROFILE" ]; then
    echo "Embedding provisioning profile"
    cp "$PROFILE" "$APP/Contents/embedded.provisionprofile"

    if [ -n "${CODESIGN_IDENTITY:-}" ]; then
        codesign --force --deep --timestamp --options runtime \
            --sign "$CODESIGN_IDENTITY" \
            ${ENTITLEMENTS_FILE:+--entitlements "$ENTITLEMENTS_FILE"} \
            "$APP"
        echo "Re-signed with $CODESIGN_IDENTITY"
    else
        echo "CODESIGN_IDENTITY not set — profile embedded but bundle is only ad-hoc signed."
    fi
fi

echo
echo "Built: $APP"
if codesign -d --entitlements - "$APP" 2>&1 | grep -q "hid.virtual.device"; then
    echo "Entitlement present: com.apple.developer.hid.virtual.device"
    echo "Verify macOS accepts it:  ./tools/check_virtual_hid.py"
else
    echo "No virtual-HID entitlement — the app runs as a stick visualiser."
    echo "See docs/MACOS_GAMEPAD.md."
fi
