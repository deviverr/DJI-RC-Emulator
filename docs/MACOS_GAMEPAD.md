# Virtual gamepad on macOS

On Windows this app creates a virtual Xbox 360 controller through the
[ViGEm](https://vigem.org/) bus driver. macOS has no equivalent, so the port
uses the closest thing the system offers: **IOHIDUserDevice**, an IOKit API
that lets a userspace process publish a HID device the rest of the system —
SDL, Unity, and Apple's GameController framework — treats as a real gamepad.

The implementation lives in `src/gamepad_macos.py`. It publishes a gamepad with
four 16-bit stick axes, two 8-bit triggers and 16 buttons, and pushes one HID
input report per RC packet.

## The catch: an entitlement is required

Since macOS 11, `IOHIDUserDeviceCreate` only returns a device to a process whose
code signature carries `com.apple.developer.hid.virtual.device`. Without it the
call returns `NULL` — there is no error message and no fallback, which is why
the app reports the situation explicitly instead of silently doing nothing.

This is a *managed* entitlement: Apple grants it per developer account. You
cannot self-issue it, and running as `root` does not bypass the check.

**What still works without it:** everything except the gamepad output. The RC
connects, sticks and buttons are read live, the visualiser updates, expo/rates/
deadzones/axis mapping all apply. The app runs as a fully functional RC monitor.

## Requesting and using the entitlement

1. Request `com.apple.developer.hid.virtual.device` for your team through the
   Apple Developer portal ("Contact Us" → Certificates, Identifiers & Profiles).
2. Once granted, add it to an App ID and generate a provisioning profile.
3. Build with the entitlement attached:

   ```bash
   export CODESIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)"
   export ENTITLEMENTS_FILE="packaging/entitlements.plist"
   ./build.sh
   ```

4. Launch `dist/DJI RC Emulator.app`. The status line should read
   **"Virtual HID gamepad ready"**, and the gamepad appears to games as
   *DJI RC Virtual Gamepad*.

To check whether the current build can create the device at all:

```bash
.venv/bin/python -c "from src.gamepad_macos import MacVirtualGamepad; \
d = MacVirtualGamepad(); d.open(); print('OK'); d.close()"
```

## Alternatives if you cannot get the entitlement

- **Run the sim on Windows, the RC on Windows.** The original ViGEm path is
  unchanged and still the smoothest option.
- **A DriverKit system extension.** A signed `.dext` can publish a virtual HID
  device without the userspace entitlement, but needs its own Apple-granted
  entitlements plus user approval in System Settings. This is how
  [Karabiner-DriverKit-VirtualHIDDevice](https://github.com/pqrs-org/Karabiner-DriverKit-VirtualHIDDevice)
  works for keyboards and pointing devices.
- **Use the app as a monitor.** Stick calibration, deadzone and expo tuning, and
  verifying the RC talks DUML at all are all fully available without any
  entitlement.
