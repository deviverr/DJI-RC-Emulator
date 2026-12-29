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

Tested on macOS 27, Apple Silicon:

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
in real time over ADB, the live view tracks, and expo, rates, deadzones, axis
mapping, button mapping and profiles all apply. The app is a complete RC monitor
and tuning tool; it just cannot hand a controller to other applications.

The app says "The virtual gamepad did not start" in that state.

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
3. When granted, open the bridge's App ID (`art.deviver.djircemulator.bridge`)
   under **Certificates, Identifiers & Profiles → Identifiers**, tick **HID
   Virtual Device** on the *Capabilities* tab and save. The approval alone does
   nothing until this is done. Xcode then makes the development profile by
   itself; a release needs a **Developer ID** certificate and profile.

macOS 15 and later also expose `CoreHID.HIDVirtualDevice`, a supported public
API for the same thing. It requires exactly the same entitlement, so it is not a
way around this step.

## The user's permission

The entitlement is not enough on its own. macOS also asks the *user*: the app
has to be allowed under **System Settings → Privacy & Security →
Accessibility**, once. Without it the kernel refuses the device
(`kTCCServicePostEvent denied` in the system log) although everything is signed
correctly. The app shows the system's request on the first start and creates the
gamepad as soon as it is switched on, without a restart.

macOS checks this for the program that started the bridge. Terminal and SSH
often have the permission already, so a test from there passes while the same
app opened from Finder is refused. An ad-hoc signed app loses the permission on
every rebuild; one signed with a certificate keeps it.

## The bridge, and why it exists

A managed entitlement is only honoured when a provisioning profile carrying it
is embedded in a signed app bundle. A PyInstaller bundle is a poor host for
that: Xcode does not manage it, so the profile and entitlement must be grafted
on by hand and re-applied on every build.

So the entitled part is split out. `xcode/DJIRCBridge.xcodeproj` builds
**DJI RC Bridge.app**, a small agent (no Dock icon, no window) that owns the
virtual gamepad and does nothing else. Xcode manages its signing and
provisioning normally.

    Python app  --17-byte HID reports on stdin-->  DJI RC Bridge.app  -->  macOS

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

Signing needs the key in your login keychain, so run this in Terminal on the
Mac, not over SSH (`errSecInternalComponent` means the keychain was locked).

Then run `./build.sh`: it puts a signed bridge into the app, under
`Contents/Helpers`. The app also finds a bridge beside its own bundle or in
`/Applications`.

Signed this way the bridge only runs on Macs registered with your team. For a
release, create a **Developer ID** profile for the bridge's App ID at
**Certificates, Identifiers & Profiles → Profiles** (Xcode cannot make it: it
asks for the development variant of the capability), open the file once to
install it, and pass its name:

```bash
DEVELOPMENT_TEAM=ABCDE12345 BRIDGE_PROFILE="My profile" ./xcode/build_bridge.sh
```

`build.sh` refuses to notarise an app whose bridge is not signed with Developer ID.

Check where it stands at any point:

```bash
"xcode/build/Build/Products/Release/DJI RC Bridge.app/Contents/MacOS/DJI RC Bridge" < /dev/null
```

`READY DJI RC Virtual Gamepad` means it works. `REFUSED ...` means the
entitlement is not in effect, or the program you started it from lacks the
permission described above.

## Verifying

```bash
# Is the entitlement on the bridge inside the app?
codesign -d --entitlements - "dist/DJI RC Emulator.app/Contents/Helpers/DJI RC Bridge.app" 2>&1 | grep hid.virtual

# Does macOS hand over a device?
./tools/check_virtual_hid.py
```

`tools/check_virtual_hid.py` prints `SUCCESS` and the device it created, or the
reason it was refused. In the app the status line reads **Virtual HID gamepad
ready**, and games see a controller named *DJI RC Virtual Gamepad*.

## What the gamepad looks like

The bridge (macOS 15 or newer) publishes *DJI RC Virtual Gamepad* with the vendor
and product ID and the input report of an Xbox Wireless Controller. ViGEm does
the same on Windows, with an Xbox 360 pad. Apple's GameController framework only
accepts pads it knows: with an ID of our own it refused the device, and games
built on it saw no controller. Vibration is not implemented.

The model matters too. The product ID is `0B23`, not the more common `0B13`: SDL,
which Roblox and many other games use, reads a `0B13` itself, takes a virtual one
for a controller on a cable and drops every report. macOS does not let an app
change the "Virtual" transport that causes this. SDL leaves `0B23` to Apple's
framework, and there it works (checked with SDL 3.4.2 on macOS 27).

| Element | Report field | Range |
|---------|--------------|-------|
| Left stick | `X`, `Y` | 0..65535, up is 0 |
| Right stick | `Z`, `Rz` | 0..65535, up is 0 |
| Triggers | Brake, Accelerator | 0..1023 |
| D-pad | Hat switch | 0 released, 1 up, then clockwise |
| Buttons | bit mask | A, B, X, Y, LB, RB, Back, Start, LS, RS |

All eight stick directions and both dials were checked with a real DJI RC
(RM330) on macOS 27.

**Settings → Gamepad** can turn it into a DualShock 4 (`054C:09CC`) or a DualSense
(`054C:0CE6`). They use the reports of the USB versions, 64 bytes with 8-bit sticks.
SDL reads these itself and here a "cable" is right. macOS shows a DualSense to games
only after it has answered three feature reports (calibration, address, firmware), so
the bridge answers them. Other Xbox models SDL reads itself (`0B20`, `02FD`) fail like
`0B13`. The bridge takes the name of the gamepad as its argument and knows these three
only.

One HID input report is pushed per RC sample, and identical consecutive reports
are suppressed.
