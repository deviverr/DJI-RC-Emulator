<p align="center">
  <img src="assets/banner.png" alt="DJI RC Emulator Banner" width="100%">
</p>

<h1 align="center">
  <img src="assets/icon.png" alt="Icon" width="32" height="32">
  DJI RC Emulator
</h1>

<p align="center">
  <strong>v1.4</strong> — by <a href="https://deviver.art">deviver</a><br>
  Turns your DJI RC controller into a virtual Xbox or PlayStation controller for FPV simulators and games
</p>

<p align="center">
  <a href="https://ko-fi.com/deviver"><img src="https://img.shields.io/badge/Ko--fi-Support%20deviver-ff5e5b?logo=ko-fi&logoColor=white" alt="Support on Ko-fi"></a>
  <a href="https://github.com/deviverr/DJI-RC-Emulator/releases"><img src="https://img.shields.io/github/v/release/deviverr/DJI-RC-Emulator?color=44aaff&label=Download" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/platform-Windows%2010%2F11-0078d4?logo=windows" alt="Windows">
  <img src="https://img.shields.io/badge/platform-macOS%2014.4%2B-000000?logo=apple" alt="macOS">
</p>

---

Use your **DJI RC, RC 2, RC Pro, RC Pro 2 or RC-N1/N2/N3** as a virtual **Xbox or PlayStation controller** in **Liftoff**, **VelociDrone**, **DCL**, or any other game, on **Windows** and **macOS**.

The RC connects via **USB-C**. The app reads its sticks, dials and buttons and shows
them to games as a gamepad. They can press keys and mouse buttons as well.

<p align="center">
  <img src="assets/screenshot.png" alt="The main screen with a DJI RC" width="680">
</p>
<p align="center">
  <img src="assets/controllers.png" alt="The drawings of the DJI RC 2, RC Pro, RC Pro 2 and RC-N1" width="680">
</p>
<p align="center">
  <img src="assets/settings.png" alt="Choosing what the buttons and dials do, dark theme, with a DJI RC Pro" width="680">
</p>

---

## Features

- **Your controller on the screen** — sticks, dials and buttons move live; click
  one to change what it does. If something is missing, the drawn screen says what
  and helps
- **The right picture** — DJI RC, RC 2, RC Pro, RC Pro 2 and RC-N1/N2/N3 each have
  their own, chosen by itself when you plug one in (or by you under Settings →
  Connection)
- **6 channels** — 4 stick axes and both dials
- **Anything on any control** — every dial, button and stick direction can press a
  gamepad button, any key or shortcut, a mouse button, the wheel, a media key, move
  the pointer, switch the profile or pause, see [Assignments](#assignments)
- **Several gamepads** — games see an Xbox controller, a DualShock 4 or, on macOS, a
  DualSense
- **Dials and buttons** — the dials work on every controller. The
  buttons themselves can be read only on an RC Pro; the app lists just what your
  controller really sends, see [Buttons](#buttons)
- **Triggers** — a stick or dial as LT or RT, or a full pull from any control
- **Curves** — expo, rate, dead zone and smoothing for every axis, with a live point
  on the curve; invert
- **Stick layout** — modes 1 to 4 or your own; a dial can move a stick axis too
- **Profiles** — a set of settings for every game, one click to switch
- **Connects by itself** — on launch, when plugged in later and after a lost cable
- **Low latency** — every RC sample goes straight to the gamepad
- **Log** — what the app has been doing, to read, copy or save. Also in `app.log`
  next to `config.json`
- **Light and dark** — like the system, or your choice
- **Setup guide** — on the first run and under Settings → App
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
- **macOS 14.4+ (Apple silicon, tested on macOS 27 only)** — unzip, open
  `DJI RC Emulator.app`. The build is signed with a Developer ID but not notarised
  by Apple, so macOS blocks the first start: allow it under
  **System Settings → Privacy & Security → Open Anyway**. The gamepad needs
  macOS 15 and your permission under **Privacy & Security → Accessibility**; the
  app asks for it.

> **1.4 is a pre-release.** On macOS the gamepads were checked with the two ways games
> read them, Apple's GameController and SDL, and an earlier build in a game with a real
> DJI RC (RM330). The Windows build has only been tested with simulated input.
> Please [report how it went](https://github.com/deviverr/DJI-RC-Emulator/issues).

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

> **Virtual gamepad on macOS:** macOS has no ViGEm. A small signed helper inside the
> app makes the gamepad, which macOS only allows with Apple's
> `com.apple.developer.hid.virtual.device` entitlement. The ready-made app has it.
> If you build the app yourself without that entitlement, the sticks move in the
> app, but games see no gamepad. Details and signing steps:
> [docs/MACOS_GAMEPAD.md](docs/MACOS_GAMEPAD.md).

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
3. **Wait for "Ready to play"** — the app looks for the RC by itself. If something is missing, the screen says what. To choose a controller yourself, use the list at the bottom
4. **Move the sticks** — they move in the app too
5. **Open your simulator** (Liftoff, etc.) — choose the gamepad
6. **Adjust** — click a stick, dial or button in the app, or open Settings. Changes apply at once and are kept in the current profile

### Assignments

Click a dial, a button or a stick in the app and choose what it does:

| Choice | What happens |
|--------|--------------|
| Key or shortcut… | press the key you want, for example `W`, `Esc` or `Ctrl + Shift + F5`. It is held as long as the control is |
| Gamepad button | also the triggers, fully pressed, and the Xbox or PS button (on macOS the PS button only) |
| Mouse | clicks, the wheel, or the pointer, which moves faster the further you push |
| Sound and music | volume, mute, play, next, previous |
| This app | next or previous profile, pause (games get nothing until you resume) |

- Sticks have such choices for up, down, left and right, at the end of their page. To use
  a stick for keys only (WASD, say), set its axes to Nothing under **Stick layout**.
- Keys go to the window in front, so nothing is pressed while this app itself is in front.
- A key is a place on the keyboard with its US name, whatever layout is switched on.
- Windows does not let keys through to games started as administrator, unless this app
  is too. Some games with anti-cheat ignore keys from other programs; the gamepad works
  there. On macOS the keys need the same Accessibility permission as the gamepad. They
  are not available on Linux.

### Gamepads

**Settings → Gamepad** chooses what games see. Every profile has its own.

| Gamepad | Windows | macOS 15+ |
|---------|---------|-----------|
| Xbox | Xbox 360 | Xbox Series X |
| DualShock 4 | yes (not tested with the driver yet) | yes |
| DualSense | no, ViGEm does not have it | yes |

Stay with Xbox if the game has no PlayStation pictures: its sticks are finer. Vibration,
touchpad and motion sensors are not there.

### Buttons

Buttons can only be mapped if the controller reports them:

| Connection | What reaches the app |
|------------|----------------------|
| RC Pro over ADB (measured on an RC Pro Enterprise) | photo, video, 5-way stick, both small side buttons, both dials |
| RC Pro over USB | both dials |
| DJI RC (measured on an RM330) | both dials. The photo and video buttons do not reach the computer |
| RC 2, RC Pro 2 | both dials (not measured) |
| RC-N1, N2, N3 | the dial |

The app shows only what arrives over the connection in use. C1, C2, Fn, Pause and
RTH are handled inside the controllers and never reach the computer, so they
cannot be used. Should a controller send a button that is not in this table, it
appears in the settings as soon as you press it.

---

## Supported Controllers

| Controller | Status |
|-----------|--------|
| DJI RC (RM330) | ✅ Tested with the real controller: 1.1 on Windows, sticks and dials with the virtual gamepad on macOS 27. Its buttons do not reach the computer |
| DJI RC-N1 | Should work (same protocol) |
| DJI RC 231 (Mavic 3) | Should work (same protocol) |
| DJI RC-N2, RC-N3 | Should work (same protocol) |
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
mapping, the window and the settings, using simulated controllers. No hardware or driver is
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

The **Log** button shows what the app has been doing. Attach the saved log when you
report a problem. It can contain your user name (in folder paths) and the serial
number of your controller; remove them first if you want to keep them private.

### "Install the virtual gamepad" (Windows)
- Install ViGEm Bus Driver from [github.com/nefarius/ViGEmBus/releases](https://github.com/nefarius/ViGEmBus/releases)
- Restart the app; if that is not enough, the PC

### "Allow the virtual gamepad" (macOS)
- Turn on DJI RC Emulator under System Settings → Privacy & Security → Accessibility

### "The virtual gamepad did not start" (macOS)
- Expected on macOS 14 (the gamepad needs macOS 15), and in builds without a
  helper signed with the virtual-HID entitlement
- The connection, the live view and all settings still work
- See [docs/MACOS_GAMEPAD.md](docs/MACOS_GAMEPAD.md)

### Sticks lag by about a second (smart controllers)

- The app is on the DUML transport instead of ADB. The DUML stick register only
  refreshes at ~1 Hz on these controllers, so this is a firmware limit, not
  tuning.
- Check ADB sees the controller: `adb devices -l` should list it as `device`,
  not `unauthorized`
- Enable developer mode and USB debugging on the controller, replug, and accept
  the prompt on its screen
- Pick your controller in the list at the bottom; ADB entries are marked **(real-time)**

### RC not detected
- USB-C must be in the **bottom port** (not top/side)
- Windows: check Device Manager for "DJI USB VCOM" ports; for RM330/RC2 install
  the WinUSB driver via Zadig when prompted
- macOS: run `system_profiler SPUSBDataType | grep -i dji` to confirm the RC
  enumerates, then quit DJI Assistant 2 / Virtual Flight and any `adb` server
  (`adb kill-server`) — they hold the interface open

### Sticks not responding
- Click **Connect** and wait for "Ready to play"
- Disconnect and reconnect if sticks respond slowly

---

## Credits

- Protocol based on [DJI_RC-N1_SIMULATOR_FLY_DCL](https://github.com/) by Ivan Yakymenko
- Virtual gamepad via [ViGEm](https://vigem.org/) and [vgamepad](https://pypi.org/project/vgamepad/) on Windows
- Virtual gamepad via CoreHID on macOS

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
