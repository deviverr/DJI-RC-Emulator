<p align="center">
  <img src="assets/banner.png" alt="DJI RC Emulator Banner" width="100%">
</p>

<h1 align="center">
  <img src="assets/icon.png" alt="Icon" width="32" height="32">
  DJI RC Emulator
</h1>

<p align="center">
  <strong>v1.2</strong> — by <a href="https://deviver.art">deviver</a><br>
  Turns your DJI RC controller into a virtual Xbox 360 gamepad for FPV simulators
</p>

<p align="center">
  <a href="https://ko-fi.com/deviver"><img src="https://img.shields.io/badge/Ko--fi-Support%20deviver-ff5e5b?logo=ko-fi&logoColor=white" alt="Support on Ko-fi"></a>
  <a href="https://github.com/deviverr/DJI-RC-Emulator/releases"><img src="https://img.shields.io/github/v/release/deviverr/DJI-RC-Emulator?color=44aaff&label=Download" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/platform-Windows%2010%2F11-0078d4?logo=windows" alt="Windows">
  <img src="https://img.shields.io/badge/platform-macOS%2014.4%2B-000000?logo=apple" alt="macOS">
</p>

---

Use your **DJI RC** (RM330, RC-N1, RC-N2, RC231, etc.) as a virtual **Xbox 360 controller** in **Liftoff**, **VelociDrone**, **DCL**, or any PC game.

The RC connects via **USB-C** and the app reads sticks/buttons over the DJI DUML protocol, then emulates a gamepad via ViGEm.

<p align="center">
  <img src="assets/screenshot.png" alt="DJI RC Emulator Screenshot" width="680">
</p>

---

## Features

- **Live stick visualization** — see both sticks move in real-time
- **6-channel support** — 4 sticks + camera wheel + scroll wheel
- **Button mapping** — photo, video, 5-way stick, side buttons and both dials
  mapped to Xbox buttons (which of them work depends on the controller, see
  [Buttons](#buttons))
- **Auto-connect** — finds the RC on launch, or when it is plugged in later
- **Expo / Rates curves** — adjustable per-axis
- **Axis remapping** — swap sticks, invert axes, Mode 1/2/3/4 presets
- **Deadzones** — configurable per-axis
- **Auto-reconnect** — handles USB disconnect/reconnect gracefully
- **Low latency** — every RC sample goes straight to the gamepad
- **Setup wizard** — first-run tutorial with dependency checks
- **Persistent config** — settings are kept in `config.json` in
  `%APPDATA%\DJI RC Emulator` (Windows) or
  `~/Library/Application Support/DJI RC Emulator` (macOS). From source, a
  `config.json` in the project folder is used instead if there is one

---

## Download

Ready-made builds are on the [releases page](https://github.com/deviverr/DJI-RC-Emulator/releases);
they need no Python.

- **Windows 10/11** — unzip, run `DJI RC Emulator.exe`. The
  [ViGEm Bus Driver](https://github.com/nefarius/ViGEmBus/releases) must be
  installed for games to see a gamepad.
- **macOS 14.4+ (Apple silicon, tested on macOS 27 only)** — unzip, open `DJI RC Emulator.app`. The build is not
  signed by Apple, so macOS blocks the first start: allow it under
  **System Settings → Privacy & Security → Open Anyway**. On macOS the app is a
  live monitor and does not create a gamepad yet (see below).

> **1.2 is a pre-release.** The macOS port was developed with real controllers,
> but the finished 1.2 builds have only been tested with simulated input. If
> you try it with a real RC, please
> [report how it went](https://github.com/deviverr/DJI-RC-Emulator/issues).

---

## Requirements

### Windows 10/11

1. **Python 3.10+** — [python.org/downloads](https://www.python.org/downloads/)
   (only to run from source)
2. **ViGEm Bus Driver** — **REQUIRED** for virtual gamepad
   - Download from: [github.com/nefarius/ViGEmBus/releases](https://github.com/nefarius/ViGEmBus/releases)
   - Run the installer from the latest release, then reboot
   - From source, `pip install` of the `vgamepad` package starts a ViGEm
     installer by itself when the driver is missing
3. **ADB** — `winget install Google.PlatformTools`, needed for real-time sticks
   on smart controllers such as the RC Pro (see the note below)
4. **DJI RC controller** connected via USB-C (bottom port)

### macOS 14.4+

1. **Python 3.10+** — [python.org/downloads](https://www.python.org/downloads/) or `brew install python`
2. **libusb** — `brew install libusb` (a copy is also bundled with the `libusb`
   pip package, so this is only a fallback)
3. **ADB** — `brew install --cask android-platform-tools`, required for
   real-time sticks on smart controllers (see below)
4. **DJI RC controller** connected via USB-C (bottom port)
5. No driver install is needed — the DUML interface is vendor-specific, so
   libusb claims it directly. There is no Zadig step and no kext.

> **RC Pro controllers need ADB.** On an RC Pro / RC Pro Enterprise the DUML
> interface answers stick queries from a register the firmware refreshes about
> **once per second** — measured at 300 responses/s but ~0.95 value changes/s, on
> every cmd_set `0x06` command that carries channel data. It is unusable for
> flying. These controllers run Android and expose the gimbals as a real input
> device (`DJI embedded joystick`, ABS_X/Y/Z/RX/RY/RZ plus the full button set),
> which the app streams over ADB instead — event-driven, no polling ceiling.
> Enable **developer mode + USB debugging** on the controller and accept the
> authorisation prompt. This applies to Windows and macOS alike.
>
> The DJI RC (RM330) also works without ADB: its raw stick register is live, and
> the app picks it by itself. Controllers without an Android side (RC-N1 and
> friends) keep using the DUML path automatically.

> **Virtual gamepad on macOS:** macOS has no ViGEm. The app publishes a virtual
> HID gamepad through `IOHIDUserDevice` instead, which macOS only grants to apps
> code-signed with the `com.apple.developer.hid.virtual.device` entitlement.
> Without that entitlement the RC still connects and every stick, button and
> tuning feature works — you just get a live monitor rather than a gamepad games
> can see. Full details and signing steps: [docs/MACOS_GAMEPAD.md](docs/MACOS_GAMEPAD.md).

---

## Installation

### Windows

```bash
# 1. Install ViGEm Bus Driver first (see link above)

# 2. Install Python dependencies
pip install -r requirements.txt

# 3. Connect your DJI RC via USB-C

# 4. Run the app
python main.py
# Or double-click start.bat
```

Or use `setup_and_run.bat` for automatic dependency installation on first run.

### macOS / Linux

```bash
# One command — creates a venv, installs dependencies, launches the app
./setup_and_run.sh
```

Or manually:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

---

## Usage

1. **Connect your DJI RC** to your PC via the USB-C port on the bottom of the controller
2. **Launch the app** — run `start.bat` or `python main.py`
3. **Wait for the green status** — the app looks for the RC by itself. If it is not found, click **Scan**, select it from the dropdown and click **Connect**
4. **Move the sticks** — you should see them move in the visualizer
5. **Open your simulator** (Liftoff, etc.) — configure it to use the Xbox 360 controller
6. **Adjust settings** — click Settings to tune expo, rates, deadzones, and button mapping

### Buttons

Buttons can only be mapped if the controller reports them:

| Connection | What reaches the app |
|------------|----------------------|
| ADB (measured on an RC Pro Enterprise) | photo, video, 5-way stick, both side buttons, both dials |
| DUML (measured on an RM330) | both dials only |

C1, C2, Fn and Pause/RTH are handled inside these controllers and never reach
the computer. They stay in the mapping list for models that do send them.

---

## Supported Controllers

| Controller | Status |
|-----------|--------|
| DJI RC (RM330) | ✅ Tested with the real controller: 1.1 on Windows, sticks and dials with the virtual gamepad on macOS 27. No buttons over plain USB |
| DJI RC-N1 | Should work (same protocol) |
| DJI RC 231 (Mavic 3) | Should work (same protocol) |
| DJI RC-N2 | Should work (same protocol) |
| DJI RC 2 | Should work (same protocol) |
| DJI RC Pro | Should work (same ADB path as RC Pro Enterprise) |
| DJI RC Pro Enterprise (RM510) | ✅ Tested in development on macOS — ADB transport |
| DJI RC Pro 2 | Untested |

---

## Building Executable

```bash
pip install pyinstaller
pyinstaller DJI_RC_Emulator.spec --noconfirm
# Windows: build.bat     macOS / Linux: ./build.sh
```

Output:

| Platform | Path |
|----------|------|
| Windows | `dist/DJI RC Emulator/DJI RC Emulator.exe` |
| macOS | `dist/DJI RC Emulator.app` |
| Linux | `dist/DJI RC Emulator/` |

### Tests

```bash
python -m unittest discover -s tests -t .
```

They cover the DUML and ADB parsing, the connection logic, the stick and button
mapping and the settings, using simulated controllers. No hardware or driver is
needed.

### Distributing the macOS build

The app is distributed with **Developer ID + notarisation**, not through the App
Store: the App Store sandbox cannot spawn `adb`, which would drop smart
controllers to the 1 Hz DUML register.

Distribution needs a **Developer ID Application** certificate. An Apple
Development certificate signs fine for local testing but Gatekeeper rejects it
on other machines — check with `security find-identity -v -p codesigning`, and
create one in Xcode → Settings → Accounts → Manage Certificates if it is missing.

```bash
# One-time notarytool credentials
xcrun notarytool store-credentials "djirc" \
    --apple-id you@example.com --team-id TEAMID --password APP-SPECIFIC-PASSWORD

# Sign and notarise
export CODESIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)"
export NOTARY_PROFILE="djirc"
./build.sh
```

`build.sh` signs every nested binary with the hardened runtime, verifies the
signature, submits for notarisation, staples the ticket and reports the
Gatekeeper verdict. Without `NOTARY_PROFILE` it stops after signing.

To include the virtual gamepad, build and sign the bridge first with
`DEVELOPMENT_TEAM=TEAMID ./xcode/build_bridge.sh`; `build.sh` then puts it into
the app. This signs for development, which only works on Macs registered with
your team. For a release also set `BRIDGE_PROFILE` to the name of a Developer ID
provisioning profile. See [docs/MACOS_GAMEPAD.md](docs/MACOS_GAMEPAD.md).

---

## Troubleshooting

### "ViGEm not available" error (Windows)
- Install ViGEm Bus Driver from [github.com/nefarius/ViGEmBus/releases](https://github.com/nefarius/ViGEmBus/releases)
- Reboot after installing

### "Unavailable — visualiser only" (macOS)
- If it says *Allow in Privacy → Accessibility*, turn on DJI RC Emulator under
  System Settings → Privacy & Security → Accessibility
- Expected unless the app contains a bridge signed with the virtual-HID
  entitlement, or on macOS 14 (the bridge needs macOS 15)
- The RC connection, stick visualiser and all tuning still work
- See [docs/MACOS_GAMEPAD.md](docs/MACOS_GAMEPAD.md)

### Sticks lag by about a second (smart controllers)

- The app is on the DUML transport instead of ADB. The DUML stick register only
  refreshes at ~1 Hz on these controllers, so this is a firmware limit, not
  tuning.
- Check ADB sees the controller: `adb devices -l` should list it as `device`,
  not `unauthorized`
- Enable developer mode and USB debugging on the controller, replug, and accept
  the prompt on its screen
- Pick your controller in the device dropdown; ADB entries are marked **(real-time)**

### RC not detected
- USB-C must be in the **bottom port** (not top/side)
- Windows: check Device Manager for "DJI USB VCOM" ports; for RM330/RC2 install
  the WinUSB driver via Zadig when prompted
- macOS: run `system_profiler SPUSBDataType | grep -i dji` to confirm the RC
  enumerates, then quit DJI Assistant 2 / Virtual Flight and any `adb` server
  (`adb kill-server`) — they hold the interface open

### Sticks not responding
- Click "Connect" and check for green status
- Disconnect and reconnect if sticks respond slowly

---

## Credits

- Protocol based on [DJI_RC-N1_SIMULATOR_FLY_DCL](https://github.com/) by Ivan Yakymenko
- Virtual gamepad via [ViGEm](https://vigem.org/) and [vgamepad](https://pypi.org/project/vgamepad/) on Windows
- Virtual gamepad via `IOHIDUserDevice` (IOKit) on macOS

---

## Support

If you find this useful, consider supporting development:

☕ **[Ko-fi — deviver](https://ko-fi.com/deviver)**

🌐 **[deviver.art](https://deviver.art)**

---

## License

MIT License

The ready-made builds also contain Python, Qt / PySide6 (LGPL v3), libusb
(LGPL v2.1), pyusb, pyserial and, on Windows, vgamepad with ViGEmClient (MIT).
