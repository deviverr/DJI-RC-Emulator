# Virtual gamepad on macOS

On Windows this app creates a virtual Xbox 360 controller through the
[ViGEm](https://vigem.org/) bus driver. macOS has no equivalent. This document
records what was tested, why the entitlement is required, and exactly what to do
once Apple grants it.

## Why an entitlement is unavoidable

macOS offers one userspace route to publishing a HID device: **IOHIDUserDevice**
(IOKit). Since macOS 11 the kernel only returns a device to a process whose code
signature carries `com.apple.developer.hid.virtual.device`. Without it
`IOHIDUserDeviceCreate` returns `NULL` — no error, no fallback.

Tested on macOS 27 (Tahoe), Apple Silicon:

| Attempt | Result |
|---------|--------|
| Normal user, unsigned | `NULL` |
| **root (`sudo`), unsigned** | **`NULL`** |

Root does not bypass it. This is a code-signature check, not a privilege check.

DriverKit is not a way around it either: a `.dext` that publishes a virtual HID
device needs `com.apple.developer.driverkit` and
`com.apple.developer.driverkit.family.hid.device`, which are also Apple-granted.
The same wall, one layer down.

For context, LizardByte's Sunshine hit exactly this. Their
[libvirtualhid](https://app.lizardbyte.dev/2026-08-16-introducing-libvirtualhid-and-virtual-hid-driver/)
(August 2026) supports keyboard and mouse on macOS; virtual gamepads are still
listed as planned future work. There is no shipping third-party driver to
piggyback on.

## What works without it

Everything except the gamepad output. The RC connects, sticks and buttons stream
in real time over ADB, the visualiser tracks, and expo, rates, deadzones, axis
mapping, button mapping and profiles all apply. The app is a complete RC monitor
and tuning tool; it just cannot hand a controller to other applications.

The status line says `Unavailable — visualiser only` in that state.

## Getting the entitlement

`com.apple.developer.hid.virtual.device` is a **managed** entitlement: Apple
grants it per developer account. You cannot self-issue it.

1. **Paid Apple Developer Program membership** ($99/year). A free account cannot
   request managed entitlements.
2. Request the entitlement at
   <https://developer.apple.com/contact/request/> — look for the HID / virtual
   device request form, or file under "Provisioning and Entitlements". Describe
   the use case: a virtual HID gamepad that mirrors a physically attached DJI
   remote controller so simulators can read it.
3. When granted, the entitlement is attached to your team. In **Certificates,
   Identifiers & Profiles**, create (or edit) an App ID for
   `art.deviver.djircemulator`, enable the entitlement on it, and generate a
   **Developer ID provisioning profile** for that App ID.

## Building with it

Managed entitlements are only honoured when a matching provisioning profile is
embedded in the bundle.

```bash
# 1. Put the downloaded profile in place (build.sh embeds it automatically)
cp ~/Downloads/DJI_RC_Emulator.provisionprofile packaging/embedded.provisionprofile

# 2. Build, sign and embed
export CODESIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)"
export ENTITLEMENTS_FILE="packaging/entitlements.plist"
./build.sh
```

`packaging/entitlements.plist` already contains the entitlement. `build.sh`
copies the profile to `Contents/embedded.provisionprofile` before signing when
the file exists.

## Verifying

```bash
# Is the entitlement actually on the built binary?
codesign -d --entitlements - "dist/DJI RC Emulator.app" 2>&1 | grep hid.virtual

# Does macOS hand over a device?
./tools/check_virtual_hid.py
```

`tools/check_virtual_hid.py` prints `SUCCESS` and the device it created, or the
precise reason it was refused. The app runs the same check at launch: when it
passes, the status line reads **Virtual HID gamepad ready** and games see a
controller named *DJI RC Virtual Gamepad*.

## What the gamepad looks like

`src/gamepad_macos.py` publishes a standard HID gamepad, so SDL, Unity and
Apple's GameController framework all recognise it without a custom mapping:

| Element | Report field | Range |
|---------|--------------|-------|
| Left stick | `X`, `Y` | -32768..32767 |
| Right stick | `Rx`, `Ry` | -32768..32767 |
| Left trigger | `Z` | 0..255 |
| Right trigger | `Rz` | 0..255 |
| Buttons | 16-bit mask | A, B, X, Y, LB, RB, Back, Start, LS, RS, D-pad |

One HID input report is pushed per RC sample, and identical consecutive reports
are suppressed.
