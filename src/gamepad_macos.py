"""
macOS virtual gamepad backend.

macOS has no ViGEm equivalent. The closest built-in mechanism is
IOHIDUserDevice (IOKit), which lets a userspace process publish a HID device
that the rest of the system sees as a real gamepad.

Since macOS 11 the kernel only hands out an IOHIDUserDevice to a process whose
code signature carries the `com.apple.developer.hid.virtual.device` entitlement.
Creation simply returns NULL otherwise, which is why `MacVirtualGamepad.open()`
reports a clear, actionable error instead of silently doing nothing. See
docs/MACOS_GAMEPAD.md for how to sign the app with that entitlement.
"""
import ctypes
import ctypes.util
import logging
import os
import select
import struct
import subprocess
import sys

logger = logging.getLogger(__name__)

# The pad presents itself as an Xbox Wireless Controller, as ViGEm does on
# Windows. Apple's GameController framework only accepts pads it knows, so games
# built on it see nothing under an identity of our own. Not every Xbox model will
# do: SDL, which Roblox also uses, reads the ones it knows (0x0B13) by itself, takes
# a virtual pad for one on a cable and drops every report. It leaves 0x0B23 to Apple.
VENDOR_ID, PRODUCT_ID = 0x045E, 0x0B23

# That controller's input report, as it sends it over Bluetooth
REPORT_DESCRIPTOR = bytes([
    0x05, 0x01,                    # Usage Page (Generic Desktop)
    0x09, 0x05,                    # Usage (Game Pad)
    0xA1, 0x01,                    # Collection (Application)
    0x85, 0x01,                    #   Report ID (1)
    0x09, 0x01,                    #   Usage (Pointer)
    0xA1, 0x00,                    #   Collection (Physical)
    0x09, 0x30,                    #     Usage (X)
    0x09, 0x31,                    #     Usage (Y)
    0x15, 0x00,                    #     Logical Minimum (0)
    0x27, 0xFF, 0xFF, 0x00, 0x00,  #     Logical Maximum (65535)
    0x95, 0x02,                    #     Report Count (2)
    0x75, 0x10,                    #     Report Size (16)
    0x81, 0x02,                    #     Input (Data, Var, Abs)
    0xC0,                          #   End Collection
    0x09, 0x01,                    #   Usage (Pointer)
    0xA1, 0x00,                    #   Collection (Physical)
    0x09, 0x32,                    #     Usage (Z)  - right stick X
    0x09, 0x35,                    #     Usage (Rz) - right stick Y
    0x15, 0x00,                    #     Logical Minimum (0)
    0x27, 0xFF, 0xFF, 0x00, 0x00,  #     Logical Maximum (65535)
    0x95, 0x02,                    #     Report Count (2)
    0x75, 0x10,                    #     Report Size (16)
    0x81, 0x02,                    #     Input (Data, Var, Abs)
    0xC0,                          #   End Collection
    0x05, 0x02,                    #   Usage Page (Simulation)
    0x09, 0xC5,                    #   Usage (Brake) - left trigger
    0x15, 0x00,                    #   Logical Minimum (0)
    0x26, 0xFF, 0x03,              #   Logical Maximum (1023)
    0x95, 0x01,                    #   Report Count (1)
    0x75, 0x0A,                    #   Report Size (10)
    0x81, 0x02,                    #   Input (Data, Var, Abs)
    0x15, 0x00,                    #   Logical Minimum (0)
    0x25, 0x00,                    #   Logical Maximum (0)
    0x75, 0x06,                    #   Report Size (6)
    0x95, 0x01,                    #   Report Count (1)
    0x81, 0x03,                    #   Input (Const) - padding
    0x05, 0x02,                    #   Usage Page (Simulation)
    0x09, 0xC4,                    #   Usage (Accelerator) - right trigger
    0x15, 0x00,                    #   Logical Minimum (0)
    0x26, 0xFF, 0x03,              #   Logical Maximum (1023)
    0x95, 0x01,                    #   Report Count (1)
    0x75, 0x0A,                    #   Report Size (10)
    0x81, 0x02,                    #   Input (Data, Var, Abs)
    0x15, 0x00,                    #   Logical Minimum (0)
    0x25, 0x00,                    #   Logical Maximum (0)
    0x75, 0x06,                    #   Report Size (6)
    0x95, 0x01,                    #   Report Count (1)
    0x81, 0x03,                    #   Input (Const) - padding
    0x05, 0x01,                    #   Usage Page (Generic Desktop)
    0x09, 0x39,                    #   Usage (Hat Switch) - D-pad
    0x15, 0x01,                    #   Logical Minimum (1)
    0x25, 0x08,                    #   Logical Maximum (8)
    0x35, 0x00,                    #   Physical Minimum (0)
    0x46, 0x3B, 0x01,              #   Physical Maximum (315)
    0x66, 0x14, 0x00,              #   Unit (Degrees)
    0x75, 0x04,                    #   Report Size (4)
    0x95, 0x01,                    #   Report Count (1)
    0x81, 0x42,                    #   Input (Data, Var, Abs, Null)
    0x75, 0x04,                    #   Report Size (4)
    0x95, 0x01,                    #   Report Count (1)
    0x15, 0x00,                    #   Logical Minimum (0)
    0x25, 0x00,                    #   Logical Maximum (0)
    0x35, 0x00,                    #   Physical Minimum (0)
    0x45, 0x00,                    #   Physical Maximum (0)
    0x65, 0x00,                    #   Unit (None)
    0x81, 0x03,                    #   Input (Const) - padding
    0x05, 0x09,                    #   Usage Page (Button)
    0x19, 0x01,                    #   Usage Minimum (Button 1)
    0x29, 0x0F,                    #   Usage Maximum (Button 15)
    0x15, 0x00,                    #   Logical Minimum (0)
    0x25, 0x01,                    #   Logical Maximum (1)
    0x75, 0x01,                    #   Report Size (1)
    0x95, 0x0F,                    #   Report Count (15)
    0x81, 0x02,                    #   Input (Data, Var, Abs)
    0x15, 0x00,                    #   Logical Minimum (0)
    0x25, 0x00,                    #   Logical Maximum (0)
    0x75, 0x01,                    #   Report Size (1)
    0x95, 0x01,                    #   Report Count (1)
    0x81, 0x03,                    #   Input (Const) - padding
    0x05, 0x0C,                    #   Usage Page (Consumer)
    0x0A, 0xB2, 0x00,              #   Usage (Record) - Share button
    0x15, 0x00,                    #   Logical Minimum (0)
    0x25, 0x01,                    #   Logical Maximum (1)
    0x95, 0x01,                    #   Report Count (1)
    0x75, 0x01,                    #   Report Size (1)
    0x81, 0x02,                    #   Input (Data, Var, Abs)
    0x15, 0x00,                    #   Logical Minimum (0)
    0x25, 0x00,                    #   Logical Maximum (0)
    0x75, 0x07,                    #   Report Size (7)
    0x95, 0x01,                    #   Report Count (1)
    0x81, 0x03,                    #   Input (Const) - padding
    0xC0,                          # End Collection
])

# The PlayStation pads, as they are on a USB cable: SDL reads them itself and takes a
# virtual pad for one on a cable, which is right here. Sticks have 8 bits only.
DS4_DESCRIPTOR = bytes([
    0x05, 0x01, 0x09, 0x05, 0xA1, 0x01, 0x85, 0x01, 0x09, 0x30, 0x09, 0x31,
    0x09, 0x32, 0x09, 0x35, 0x15, 0x00, 0x26, 0xFF, 0x00, 0x75, 0x08, 0x95,
    0x04, 0x81, 0x02, 0x09, 0x39, 0x15, 0x00, 0x25, 0x07, 0x35, 0x00, 0x46,
    0x3B, 0x01, 0x65, 0x14, 0x75, 0x04, 0x95, 0x01, 0x81, 0x42, 0x65, 0x00,
    0x05, 0x09, 0x19, 0x01, 0x29, 0x0E, 0x15, 0x00, 0x25, 0x01, 0x75, 0x01,
    0x95, 0x0E, 0x81, 0x02, 0x06, 0x00, 0xFF, 0x09, 0x20, 0x75, 0x06, 0x95,
    0x01, 0x15, 0x00, 0x25, 0x7F, 0x81, 0x02, 0x05, 0x01, 0x09, 0x33, 0x09,
    0x34, 0x15, 0x00, 0x26, 0xFF, 0x00, 0x75, 0x08, 0x95, 0x02, 0x81, 0x02,
    0x06, 0x00, 0xFF, 0x09, 0x21, 0x95, 0x36, 0x81, 0x02, 0x85, 0x05, 0x09,
    0x22, 0x95, 0x1F, 0x91, 0x02, 0xC0,
])
DS5_DESCRIPTOR = bytes([
    0x05, 0x01, 0x09, 0x05, 0xA1, 0x01, 0x85, 0x01, 0x09, 0x30, 0x09, 0x31,
    0x09, 0x32, 0x09, 0x35, 0x09, 0x33, 0x09, 0x34, 0x15, 0x00, 0x26, 0xFF,
    0x00, 0x75, 0x08, 0x95, 0x06, 0x81, 0x02, 0x06, 0x00, 0xFF, 0x09, 0x20,
    0x95, 0x01, 0x81, 0x02, 0x05, 0x01, 0x09, 0x39, 0x15, 0x00, 0x25, 0x07,
    0x35, 0x00, 0x46, 0x3B, 0x01, 0x65, 0x14, 0x75, 0x04, 0x95, 0x01, 0x81,
    0x42, 0x65, 0x00, 0x05, 0x09, 0x19, 0x01, 0x29, 0x0F, 0x15, 0x00, 0x25,
    0x01, 0x75, 0x01, 0x95, 0x0F, 0x81, 0x02, 0x06, 0x00, 0xFF, 0x09, 0x21,
    0x95, 0x0D, 0x81, 0x02, 0x06, 0x00, 0xFF, 0x09, 0x22, 0x15, 0x00, 0x26,
    0xFF, 0x00, 0x75, 0x08, 0x95, 0x34, 0x81, 0x02, 0x85, 0x02, 0x09, 0x23,
    0x95, 0x2F, 0x91, 0x02, 0x85, 0x05, 0x09, 0x33, 0x95, 0x28, 0xB1, 0x02,
    0x85, 0x09, 0x09, 0x34, 0x95, 0x13, 0xB1, 0x02, 0x85, 0x20, 0x09, 0x26,
    0x95, 0x3F, 0xB1, 0x02, 0xC0,
])
PLAYSTATION_REPORT_SIZE = 64

# kind (a key of pads.PADS): vendor ID, product ID, descriptor
MODELS = {
    'xbox': (VENDOR_ID, PRODUCT_ID, REPORT_DESCRIPTOR),
    'ds4': (0x054C, 0x09CC, DS4_DESCRIPTOR),
    'ds5': (0x054C, 0x0CE6, DS5_DESCRIPTOR),
}

# Report: id, 4 stick axes, 2 triggers, D-pad hat, 15 buttons, Share button
_REPORT_FORMAT = "<BHHHHHHBHB"
REPORT_SIZE = struct.calcsize(_REPORT_FORMAT)

# Bit of each button in the mask given to send(). The names match the ones the
# config/GUI already use. The first 15 bits go into the report as they are; the
# D-pad is not made of buttons there and becomes the hat value.
BUTTON_BITS = {
    'A': 0, 'B': 1, 'X': 3, 'Y': 4,
    'LB': 6, 'RB': 7, 'Back': 10, 'Start': 11, 'Guide': 12,
    'LS': 13, 'RS': 14,
    'DPad Up': 16, 'DPad Down': 17, 'DPad Left': 18, 'DPad Right': 19,
}

# (right - left, down - up) -> hat value, clockwise from up; 0 is released
_HAT = {(0, 0): 0, (0, -1): 1, (1, -1): 2, (1, 0): 3, (1, 1): 4,
        (0, 1): 5, (-1, 1): 6, (-1, 0): 7, (-1, -1): 8}


# Bits of the PlayStation report, counted from the four bits of the D-pad on
_PLAYSTATION_BITS = {'X': 4, 'A': 5, 'B': 6, 'Y': 7, 'LB': 8, 'RB': 9, 'Back': 12, 'Start': 13,
                     'LS': 14, 'RS': 15, 'Guide': 16}


def pack_playstation(kind: str, lx: int, ly: int, rx: int, ry: int,
                     left_trigger: int, right_trigger: int, buttons: int) -> bytes:
    """One input report of a DualShock 4 or DualSense on a cable; ranges as in pack_report()."""
    sticks = [max(0, min(255, (int(v) + 32768) >> 8)) for v in (lx, ly, rx, ry)]
    triggers = [max(0, min(255, int(v))) for v in (left_trigger, right_trigger)]
    up, down, left, right = (buttons >> bit & 1 for bit in range(16, 20))
    bits = (_HAT[right - left, down - up] - 1) & 15 if right != left or down != up else 8
    bits |= sum(1 << bit for name, bit in _PLAYSTATION_BITS.items() if buttons >> BUTTON_BITS[name] & 1)
    bits |= (triggers[0] > 0) << 10 | (triggers[1] > 0) << 11      # L2 and R2 are buttons as well
    pressed, report = bits.to_bytes(3, 'little'), bytearray(PLAYSTATION_REPORT_SIZE)
    if kind == 'ds4':
        report[:10] = bytes([1, *sticks, *pressed, *triggers])
        report[30] = 0x1B               # on a cable, battery full
        report[35] = report[39] = 0x80  # no finger on the touchpad
    else:
        report[:11] = bytes([1, *sticks, *triggers, 0, *pressed])
        report[33] = report[37] = 0x80
        report[53] = 0x2A               # battery full
    return bytes(report)


def pack_report(lx: int, ly: int, rx: int, ry: int,
                left_trigger: int, right_trigger: int, buttons: int, kind: str = 'xbox') -> bytes:
    """
    Build one input report.

    Axes are signed 16-bit (-32768..32767), triggers 0..255, buttons a mask
    indexed by BUTTON_BITS.
    """
    if kind != 'xbox':
        return pack_playstation(kind, lx, ly, rx, ry, left_trigger, right_trigger, buttons)

    def axis(v):
        return max(-32768, min(32767, int(v))) + 32768

    def trigger(v):
        return max(0, min(255, int(v))) * 1023 // 255

    up, down, left, right = (buttons >> bit & 1 for bit in range(16, 20))
    return struct.pack(
        _REPORT_FORMAT, 0x01, axis(lx), axis(ly), axis(rx), axis(ry),
        trigger(left_trigger), trigger(right_trigger),
        _HAT[right - left, down - up], buttons & 0x7FFF, 0,
    )


MACOS_AVAILABLE = sys.platform == 'darwin'

_kCFStringEncodingUTF8 = 0x08000100
_kCFNumberSInt32Type = 3


class _CoreFoundation:
    """Thin ctypes wrapper over the CoreFoundation + IOKit calls we need."""

    def __init__(self):
        self.cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
        self.io = ctypes.CDLL(ctypes.util.find_library("IOKit"))

        void_p = ctypes.c_void_p
        self.cf.CFStringCreateWithCString.restype = void_p
        self.cf.CFStringCreateWithCString.argtypes = [void_p, ctypes.c_char_p, ctypes.c_uint32]
        self.cf.CFNumberCreate.restype = void_p
        self.cf.CFNumberCreate.argtypes = [void_p, ctypes.c_int, void_p]
        self.cf.CFDataCreate.restype = void_p
        self.cf.CFDataCreate.argtypes = [void_p, ctypes.c_char_p, ctypes.c_long]
        self.cf.CFDictionaryCreateMutable.restype = void_p
        self.cf.CFDictionaryCreateMutable.argtypes = [void_p, ctypes.c_long, void_p, void_p]
        self.cf.CFDictionarySetValue.argtypes = [void_p, void_p, void_p]
        self.cf.CFRelease.argtypes = [void_p]

        self.io.IOHIDUserDeviceCreate.restype = void_p
        self.io.IOHIDUserDeviceCreate.argtypes = [void_p, void_p, ctypes.c_uint32]
        self.io.IOHIDUserDeviceHandleReport.restype = ctypes.c_int
        self.io.IOHIDUserDeviceHandleReport.argtypes = [void_p, ctypes.c_char_p, ctypes.c_long]

        self._key_cb = ctypes.c_void_p.in_dll(self.cf, "kCFTypeDictionaryKeyCallBacks")
        self._val_cb = ctypes.c_void_p.in_dll(self.cf, "kCFTypeDictionaryValueCallBacks")

    def string(self, value: str):
        return self.cf.CFStringCreateWithCString(
            None, value.encode('utf-8'), _kCFStringEncodingUTF8
        )

    def number(self, value: int):
        boxed = ctypes.c_int32(value)
        return self.cf.CFNumberCreate(None, _kCFNumberSInt32Type, ctypes.byref(boxed))

    def data(self, value: bytes):
        return self.cf.CFDataCreate(None, value, len(value))

    def dictionary(self, entries: dict):
        """Build a CFMutableDictionary. str values become CFString, int -> CFNumber,
        bytes -> CFData. Returns the dictionary (caller owns it)."""
        d = self.cf.CFDictionaryCreateMutable(
            None, 0, ctypes.byref(self._key_cb), ctypes.byref(self._val_cb)
        )
        for key, value in entries.items():
            k = self.string(key)
            if isinstance(value, bytes):
                v = self.data(value)
            elif isinstance(value, bool) or isinstance(value, int):
                v = self.number(int(value))
            else:
                v = self.string(str(value))
            self.cf.CFDictionarySetValue(d, k, v)
            self.cf.CFRelease(k)
            self.cf.CFRelease(v)
        return d


class MacVirtualGamepad:
    """Virtual HID gamepad published through IOHIDUserDevice."""

    def __init__(self, kind: str = 'xbox', product: str = "DJI RC Virtual Gamepad"):
        self._kind = kind
        self._cf: _CoreFoundation | None = None
        self._device = None
        self._product = product
        self._last_report: bytes | None = None

    @property
    def is_open(self) -> bool:
        return self._device is not None

    def open(self) -> None:
        """Publish the virtual gamepad. Raises RuntimeError with guidance on failure."""
        if not MACOS_AVAILABLE:
            raise RuntimeError("MacVirtualGamepad is only usable on macOS")

        if self._kind == 'ds5':     # macOS asks it for reports, which only the bridge answers
            raise RuntimeError("The DualSense needs the bridge")
        vendor_id, product_id, descriptor = MODELS[self._kind]
        self._cf = _CoreFoundation()
        properties = self._cf.dictionary({
            "ReportDescriptor": descriptor,
            "VendorID": vendor_id,
            "ProductID": product_id,
            "Product": self._product,
            "Manufacturer": "deviver",
            # Of two pads with one serial, GameController drops both when either goes
            "SerialNumber": f"DJIRCEMU-{os.getpid()}",
            "VersionNumber": 0x0500,
            "PrimaryUsagePage": 0x01,    # Generic Desktop
            "PrimaryUsage": 0x05,        # Game Pad
        })
        try:
            device = self._cf.io.IOHIDUserDeviceCreate(None, properties, 0)
        finally:
            self._cf.cf.CFRelease(properties)

        if not device:
            raise RuntimeError(
                "macOS refused to create the virtual HID gamepad.\n\n"
                "IOHIDUserDevice requires the app to be code-signed with the "
                "com.apple.developer.hid.virtual.device entitlement (macOS 11+). "
                "Without it the RC still connects and the stick visualiser works, "
                "but no gamepad is exposed to games.\n\n"
                "See docs/MACOS_GAMEPAD.md for the signing steps and alternatives."
            )

        self._device = device
        logger.info("Virtual HID gamepad published: %s", self._product)
        # Emit one neutral report so the device shows up with sane values
        self.send(0, 0, 0, 0, 0, 0, 0)

    def close(self):
        """Send a neutral report and drop the device."""
        if self._device:
            try:
                self.send(0, 0, 0, 0, 0, 0, 0)
            except Exception:
                pass
            try:
                self._cf.cf.CFRelease(self._device)
            except Exception:
                pass
        self._device = None
        self._last_report = None

    def send(self, lx: int, ly: int, rx: int, ry: int,
             left_trigger: int, right_trigger: int, buttons: int) -> None:
        """Push one input report; see pack_report() for the ranges."""
        if not self._device:
            return

        report = pack_report(lx, ly, rx, ry, left_trigger, right_trigger, buttons, self._kind)
        # Skip identical reports — the RC polls far faster than anything reads
        if report == self._last_report:
            return
        self._last_report = report

        result = self._cf.io.IOHIDUserDeviceHandleReport(self._device, report, len(report))
        if result != 0:
            logger.debug("IOHIDUserDeviceHandleReport returned %#x", result & 0xFFFFFFFF)


# --- Permission from the user -------------------------------------------------

def stay_awake() -> int:
    """
    Tell macOS that this process does time-critical work until it ends.

    Info.plist switches App Nap off, but after the display had slept macOS still
    ran the app at the lowest priority until its window came to the front. The
    Mac itself may sleep as usual. Returns the activity object, 0 on failure.
    """
    ctypes.CDLL(ctypes.util.find_library("Foundation"))
    objc = ctypes.CDLL(ctypes.util.find_library("objc"))
    objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]

    def send(target, selector: bytes, *args, types=()):
        call = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, *types)(
            ("objc_msgSend", objc))
        return call(target, objc.sel_registerName(selector), *args)

    user_initiated_allowing_sleep, latency_critical = 0x00EFFFFF, 0xFF00000000
    reason = send(objc.objc_getClass(b"NSString"), b"stringWithUTF8String:",
                  b"Feeding the virtual gamepad", types=[ctypes.c_char_p])
    info = send(objc.objc_getClass(b"NSProcessInfo"), b"processInfo")
    activity = send(info, b"beginActivityWithOptions:reason:",
                    user_initiated_allowing_sleep | latency_critical, reason,
                    types=[ctypes.c_uint64, ctypes.c_void_p])
    return send(activity, b"retain") or 0 if activity else 0


def input_control_allowed() -> bool:
    """
    Whether the user lets this app control the Mac (Privacy -> Accessibility).

    Besides Apple's entitlement, macOS wants this consent before it creates a
    virtual input device. It asks it of the app that started the bridge, not of
    the bridge. Terminal and SSH often have it already, Finder launches do not.
    """
    lib = ctypes.CDLL(ctypes.util.find_library("ApplicationServices"))
    lib.CGPreflightPostEventAccess.restype = ctypes.c_bool   # what the kernel checks
    lib.AXIsProcessTrusted.restype = ctypes.c_bool           # the switch in Settings
    return lib.CGPreflightPostEventAccess() or lib.AXIsProcessTrusted()


def ask_for_input_control() -> None:
    """Show the system's request and list this app under Accessibility."""
    lib = ctypes.CDLL(ctypes.util.find_library("ApplicationServices"))
    lib.CGRequestPostEventAccess.restype = ctypes.c_bool
    lib.CGRequestPostEventAccess()


# --- Signed helper bridge -----------------------------------------------------
#
# The entitlement can only be granted to a signed bundle carrying a provisioning
# profile, which a PyInstaller app cannot easily be. The Xcode project in
# xcode/ builds "DJI RC Bridge.app", an agent that owns the virtual gamepad and
# accepts HID reports on stdin. When that bundle is present and entitled, this
# app drives it instead of trying to create the device itself.

BRIDGE_APP_NAME = "DJI RC Bridge.app"
BRIDGE_START_TIMEOUT = 5.0     # seconds
BRIDGE_BINARY_SUBPATH = os.path.join("Contents", "MacOS", "DJI RC Bridge")


def _bridge_search_roots() -> list:
    """Directories that may hold the signed bridge bundle."""
    roots = []
    if getattr(sys, 'frozen', False):
        exe_dir = os.path.dirname(sys.executable)
        # Inside our own .app (build.sh puts it in Contents/Helpers), and beside it
        roots += [
            os.path.join(exe_dir, "..", "Helpers"),
            os.path.join(exe_dir, "..", "Resources"),
            exe_dir,
            os.path.join(exe_dir, "..", "..", ".."),
        ]
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    roots += [
        os.path.join(here, "dist"),
        os.path.join(here, "xcode", "build", "Build", "Products", "Release"),
        here,
        "/Applications",
        os.path.expanduser("~/Applications"),
    ]
    return roots


def find_bridge_binary() -> str | None:
    """Locate the bridge executable, or None when it is not installed."""
    for root in _bridge_search_roots():
        candidate = os.path.normpath(
            os.path.join(root, BRIDGE_APP_NAME, BRIDGE_BINARY_SUBPATH)
        )
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


class BridgeGamepad:
    """
    Drives the signed bridge app, which owns the real virtual HID device.

    Presents the same send()/close() surface as MacVirtualGamepad so the two are
    interchangeable from the manager's point of view.
    """

    def __init__(self, binary: str | None = None, kind: str = 'xbox'):
        self._kind = kind
        self._binary = binary or find_bridge_binary()
        self._proc: subprocess.Popen | None = None
        self._last_report: bytes | None = None

    @property
    def is_open(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def open(self) -> None:
        """Start the bridge and wait for it to report the device came up."""
        if not self._binary:
            raise RuntimeError(
                f"{BRIDGE_APP_NAME} not found. Build and sign it with the Xcode "
                "project in xcode/, then keep it beside this app or in "
                "/Applications. See docs/MACOS_GAMEPAD.md."
            )

        self._proc = subprocess.Popen(
            [self._binary, self._kind],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, bufsize=0,
        )

        # The app is waiting on this, so do not trust the bridge to answer
        if not select.select([self._proc.stdout], [], [], BRIDGE_START_TIMEOUT)[0]:
            self._proc.kill()
            self.close()
            raise RuntimeError(f"{BRIDGE_APP_NAME} did not answer.")

        status = self._proc.stdout.readline().decode('utf-8', 'replace').strip()
        if status.startswith("READY"):
            logger.info("Virtual gamepad published by bridge: %s", status[6:])
            return

        # Not ready: surface whatever the bridge said before giving up
        detail = status
        if not detail and self._proc.stderr:
            detail = self._proc.stderr.read().decode('utf-8', 'replace').strip()
        self.close()
        raise RuntimeError(detail or "Bridge exited without publishing a device.")

    def close(self):
        """Stop the bridge; closing stdin is its shutdown signal."""
        if not self._proc:
            return
        try:
            if self._proc.stdin:
                self._proc.stdin.close()
            self._proc.wait(timeout=2.0)
        except Exception:
            try:
                self._proc.kill()
            except Exception:
                pass
        self._proc = None
        self._last_report = None

    def send(self, lx: int, ly: int, rx: int, ry: int,
             left_trigger: int, right_trigger: int, buttons: int) -> None:
        """Pack one report and hand it to the bridge."""
        if not self.is_open:
            return

        report = pack_report(lx, ly, rx, ry, left_trigger, right_trigger, buttons, self._kind)
        if report == self._last_report:
            return
        self._last_report = report

        try:
            self._proc.stdin.write(report)
        except (BrokenPipeError, OSError) as e:
            logger.error("Bridge stopped accepting reports: %s", e)
            self.close()
