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

## Signing setup

Two different certificates are involved, and only one of them can ship a release.

| Certificate | What it is for |
|-------------|----------------|
| **Apple Development** | Running and testing builds on your own machines |
| **Developer ID Application** | Distributing outside the App Store |

Check what you have:

```bash
security find-identity -v -p codesigning
```

If no `Developer ID Application` line appears for your team, create one in
**Xcode → Settings → Accounts → (your Apple ID) → Manage Certificates → + →
Developer ID Application**. This requires the Account Holder role on a paid
Apple Developer Program membership. An Apple Development certificate signs
perfectly well but Gatekeeper will reject the result on anyone else's Mac.

## Getting the entitlement

`com.apple.developer.hid.virtual.device` is a **managed** entitlement: Apple
grants it per developer account. It is not offered in Xcode's Signing &
Capabilities list, and you cannot self-issue it.

1. **Paid Apple Developer Program membership.** A free account cannot request
   managed entitlements.
2. Request it at <https://developer.apple.com/contact/request/>, under
   provisioning and entitlements. Describe the use case: a virtual HID gamepad
   mirroring a physically attached DJI remote controller so simulators can read
   it.
3. When granted, enable the entitlement on the App ID for
   `art.deviver.djircemulator` in **Certificates, Identifiers & Profiles**, then
   generate a provisioning profile for it. A **Developer ID** profile for
   release; a **Development** profile is enough to test locally first.

macOS 15 and later also expose `CoreHID.HIDVirtualDevice`, a supported public
API for the same thing. It requires exactly the same entitlement, so it is not a
way around this step.

## The bridge, and why it exists

A managed entitlement is only honoured when a provisioning profile carrying it
is embedded in a signed app bundle. A PyInstaller bundle is a poor host for
that: Xcode does not manage it, so the profile and entitlement must be grafted
on by hand and re-applied on every build.

So the entitled part is split out. `xcode/DJIRCBridge.xcodeproj` builds
**DJI RC Bridge.app**, a small agent (no Dock icon, no window) that owns the
virtual gamepad and does nothing else. Xcode manages its signing and
provisioning normally.

    Python app  --13-byte HID reports on stdin-->  DJI RC Bridge.app  -->  macOS

The bridge uses `CoreHID.HIDVirtualDevice` (macOS 15+). The main app still tries
to create the device directly first and only falls back to the bridge, so if the
Python app is ever entitled itself the helper is skipped.

### Building the bridge

In Xcode: open `xcode/DJIRCBridge.xcodeproj`, select the **DJI RC Bridge**
target, set your team under **Signing & Capabilities**, and build. Once Apple
grants the entitlement, add the **HID Virtual Device** capability there too —
`DJIRCBridge.entitlements` already lists the key.

Or from the terminal:

```bash
DEVELOPMENT_TEAM=ABCDE12345 ./xcode/build_bridge.sh
```

The result must end up somewhere the app looks: `dist/`, beside the app bundle,
or `/Applications`. The script copies it into `dist/`.

Check where it stands at any point:

```bash
"dist/DJI RC Bridge.app/Contents/MacOS/DJI RC Bridge" < /dev/null
```

`READY DJI RC Virtual Gamepad` means it works. `REFUSED ...` means the
entitlement is not in effect yet.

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
