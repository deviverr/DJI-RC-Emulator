#!/usr/bin/env python3
"""
Report whether macOS will hand this process a virtual HID gamepad.

Run it directly, or against a signed build:
    ./tools/check_virtual_hid.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.gamepad_macos import (  # noqa: E402
    MacVirtualGamepad, BridgeGamepad, find_bridge_binary, MACOS_AVAILABLE,
)


def main() -> int:
    if not MACOS_AVAILABLE:
        print("Not macOS — nothing to check.")
        return 1

    print(f"euid: {os.geteuid()}")
    bridge = find_bridge_binary()
    print(f"bridge: {bridge or 'none, trying directly'}")
    device = BridgeGamepad(bridge) if bridge else MacVirtualGamepad("DJI RC Virtual Gamepad")
    try:
        device.open()
    except Exception as e:
        print("REFUSED\n")
        print(e)
        return 1

    print("SUCCESS — virtual HID gamepad created.")
    print("Games should now see a controller named 'DJI RC Virtual Gamepad'.")
    device.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
