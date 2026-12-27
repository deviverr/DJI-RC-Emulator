#!/usr/bin/env bash
# Build, sign and optionally notarise the app.
#
#   macOS -> dist/DJI RC Emulator.app
#   Linux -> dist/DJI RC Emulator/
#
# Environment (macOS):
#   CODESIGN_IDENTITY  Signing identity. Use a "Developer ID Application: ..."
#                      identity for distribution outside the App Store.
#                      Omit for a local ad-hoc build.
#   NOTARY_PROFILE     notarytool keychain profile name. When set, the signed
#                      app is zipped, submitted, and the ticket stapled.
#
# The virtual gamepad additionally needs a signed bridge: run
# xcode/build_bridge.sh first. See docs/MACOS_GAMEPAD.md.
#
# One-time notarytool setup:
#   xcrun notarytool store-credentials "djirc" \
#       --apple-id you@example.com --team-id TEAMID --password APP-SPECIFIC-PW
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
# embedded, so the HID entitlement is only requested when that profile is present.
if [ -f "$PROFILE" ]; then
    echo "Embedding provisioning profile"
    cp "$PROFILE" "$APP/Contents/embedded.provisionprofile"
    ENTITLEMENTS="packaging/entitlements-hid.plist"
else
    ENTITLEMENTS="packaging/entitlements.plist"
    echo "No provisioning profile — building without the virtual-HID entitlement."
fi

# The signed bridge owns the virtual gamepad (see xcode/build_bridge.sh). It is
# embedded as built: signing it again here would drop its entitlement.
BRIDGE="xcode/build/Build/Products/Release/DJI RC Bridge.app"
if [ -f "$BRIDGE/Contents/embedded.provisionprofile" ] &&
   codesign -d --entitlements - "$BRIDGE" 2>/dev/null | grep -q "hid.virtual.device"; then
    if [ -n "${NOTARY_PROFILE:-}" ] &&
       ! codesign -dvv "$BRIDGE" 2>&1 | grep -q "Authority=Developer ID Application"; then
        echo "The bridge is signed for development only — a release needs it signed"
        echo "with Developer ID. See docs/MACOS_GAMEPAD.md."
        exit 1
    fi
    echo "Embedding the signed bridge"
    mkdir -p "$APP/Contents/Helpers"
    ditto "$BRIDGE" "$APP/Contents/Helpers/DJI RC Bridge.app"
else
    echo "No signed bridge — the app will not create a gamepad."
fi

SIGN_ID="${CODESIGN_IDENTITY:--}"   # "-" means ad-hoc

# Sign nested code first, then the bundle. --deep is deprecated and skips
# some nested binaries, so walk them explicitly.
echo "Signing with: $SIGN_ID"
find "$APP/Contents" \( -name "*.dylib" -o -name "*.so" -o -name "Python3" \) -type f -print0 |
    while IFS= read -r -d '' lib; do
        codesign --force --timestamp --options runtime \
            --entitlements "$ENTITLEMENTS" --sign "$SIGN_ID" "$lib" 2>/dev/null || true
    done

for fw in "$APP/Contents/Frameworks"/*.framework; do
    [ -d "$fw" ] || continue
    codesign --force --timestamp --options runtime \
        --entitlements "$ENTITLEMENTS" --sign "$SIGN_ID" "$fw" 2>/dev/null || true
done

codesign --force --timestamp --options runtime \
    --entitlements "$ENTITLEMENTS" --sign "$SIGN_ID" "$APP"

echo
codesign --verify --strict --verbose=2 "$APP" 2>&1 | sed 's/^/  /'

if codesign -d --entitlements - "$APP" 2>&1 | grep -q "hid.virtual.device"; then
    echo "  entitlement: com.apple.developer.hid.virtual.device present"
elif [ -d "$APP/Contents/Helpers/DJI RC Bridge.app" ]; then
    echo "  entitlement: carried by the embedded bridge"
else
    echo "  entitlement: no virtual-HID entitlement (app runs as a visualiser)"
fi

# Notarise when asked. Requires a real Developer ID identity, not ad-hoc.
if [ -n "${NOTARY_PROFILE:-}" ]; then
    if [ "$SIGN_ID" = "-" ]; then
        echo
        echo "Cannot notarise an ad-hoc signed app — set CODESIGN_IDENTITY."
        exit 1
    fi
    ZIP="dist/DJI-RC-Emulator.zip"
    echo
    echo "Submitting for notarisation..."
    ditto -c -k --keepParent "$APP" "$ZIP"
    xcrun notarytool submit "$ZIP" --keychain-profile "$NOTARY_PROFILE" --wait
    xcrun stapler staple "$APP"
    xcrun stapler validate "$APP"
    rm -f "$ZIP"
    ditto -c -k --keepParent "$APP" "$ZIP"
    echo "Notarised and stapled: $ZIP"
fi

echo
echo "Built: $APP"
spctl --assess --type execute --verbose=2 "$APP" 2>&1 | sed 's/^/  gatekeeper: /' || true
