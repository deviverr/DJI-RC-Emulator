#!/usr/bin/env bash
# Build "DJI RC Bridge.app" and drop it next to the main app.
#
#   DEVELOPMENT_TEAM   Team ID to sign with, e.g. ABCDE12345.
#                      Omit to build unsigned (useful for compiling only —
#                      the bridge cannot publish a device without the
#                      com.apple.developer.hid.virtual.device entitlement).
#
#   BRIDGE_PROFILE     Name of an installed Developer ID provisioning profile.
#                      Set it to sign for other people's Macs instead of your
#                      own; the team's Developer ID Application certificate has
#                      to be in the keychain. See docs/MACOS_GAMEPAD.md.
#
# You can equally open DJIRCBridge.xcodeproj in Xcode, pick your team under
# Signing & Capabilities, and hit Build. This script just automates that.
set -euo pipefail

cd "$(dirname "$0")"
DERIVED="$PWD/build"

ARGS=(-project DJIRCBridge.xcodeproj -scheme "DJI RC Bridge"
      -configuration Release -derivedDataPath "$DERIVED")

if [ -n "${BRIDGE_PROFILE:-}" ]; then
    : "${DEVELOPMENT_TEAM:?BRIDGE_PROFILE needs DEVELOPMENT_TEAM as well}"
    echo "Signing bridge for distribution with profile $BRIDGE_PROFILE"
    # Notarisation wants a secure timestamp and no get-task-allow, which Xcode
    # adds to everything it does not archive.
    ARGS+=(DEVELOPMENT_TEAM="$DEVELOPMENT_TEAM" CODE_SIGN_STYLE=Manual
           CODE_SIGN_IDENTITY="Developer ID Application"
           PROVISIONING_PROFILE_SPECIFIER="$BRIDGE_PROFILE"
           CODE_SIGN_INJECT_BASE_ENTITLEMENTS=NO
           OTHER_CODE_SIGN_FLAGS=--timestamp)
elif [ -n "${DEVELOPMENT_TEAM:-}" ]; then
    echo "Signing bridge with team $DEVELOPMENT_TEAM"
    ARGS+=(DEVELOPMENT_TEAM="$DEVELOPMENT_TEAM" CODE_SIGN_STYLE=Automatic)
else
    echo "No DEVELOPMENT_TEAM set — building unsigned."
    ARGS+=(CODE_SIGNING_ALLOWED=NO)
fi

xcodebuild "${ARGS[@]}" build

BUILT="$DERIVED/Build/Products/Release/DJI RC Bridge.app"

mkdir -p ../dist
rm -rf "../dist/DJI RC Bridge.app"
cp -R "$BUILT" ../dist/
echo
echo "Built: dist/DJI RC Bridge.app"

if codesign -d --entitlements - "../dist/DJI RC Bridge.app" 2>&1 | grep -q hid.virtual.device; then
    echo "Entitlement present — run it to confirm macOS accepts it:"
    echo "  '../dist/DJI RC Bridge.app/Contents/MacOS/DJI RC Bridge' < /dev/null"
else
    echo "No virtual-HID entitlement yet; the bridge will report REFUSED."
fi
