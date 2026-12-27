"""
ADB joystick transport for DJI smart controllers (RC Pro, RC Pro Enterprise, ...).

Why this exists
---------------
The DUML interface these controllers expose over USB answers stick queries from
a register that the firmware only refreshes about once per second. Measured on
an RC Pro Enterprise (RM510): 300 responses/s, but the values behind them change
at ~0.95 Hz on every cmd_set 0x06 command that carries channel data (0x01, 0x04,
0xF5). That is unusable for flying.

The controllers run Android, and internally the gimbals are a real input device:

    N: Name="DJI embedded joystick"
    B: ABS=3003f      # ABS_X/Y/Z/RX/RY/RZ + ABS_HAT0X/Y

which reports on change with no polling and no fixed rate ceiling. This module
streams that device over ADB and converts it into the same raw dictionary the
DUML path produces, so the rest of the app is unchanged.
"""
import logging
import os
import re
import shutil
import subprocess
import sys
import threading

logger = logging.getLogger(__name__)

# Linux evdev constants
EV_SYN = 0x00
EV_KEY = 0x01
EV_ABS = 0x03

ABS_X, ABS_Y, ABS_Z = 0x00, 0x01, 0x02
ABS_RX, ABS_RY, ABS_RZ = 0x03, 0x04, 0x05
ABS_HAT0X, ABS_HAT0Y = 0x10, 0x11

# Button codes, confirmed on an RC Pro Enterprise (RM510) by pressing each
# control and recording what reached evdev:
#
#   shutter / photo    -> BTN_TR
#   record / video     -> BTN_TL
#   5-way press        -> BTN_THUMBL
#   5-way directions   -> ABS_HAT0X / ABS_HAT0Y
#   round side button  -> BTN_A
#   arrow side button  -> KEY_BACK
#
# C1, C2, Fn and Pause/RTH produce no input event on any node — DJI's Android
# layer consumes them before evdev. They are unavailable on Windows too, so
# there is nothing to map them to.
BTN_A, BTN_B, BTN_X, BTN_Y = 0x130, 0x131, 0x133, 0x134
BTN_TL, BTN_TR = 0x136, 0x137
BTN_SELECT, BTN_START = 0x13A, 0x13B
BTN_THUMBL, BTN_THUMBR = 0x13D, 0x13E
KEY_BACK = 0x9E

# Raw range the rest of the app expects (see duml.RAW_MIN / RAW_CENTER / RAW_MAX)
RAW_MIN, RAW_CENTER, RAW_MAX = 364, 1024, 1684
RAW_SPAN = (RAW_MAX - RAW_MIN) / 2.0

# The joystick node names seen on DJI smart controllers
JOYSTICK_NAMES = ("DJI embedded joystick",)

# Where ADB usually lives when it is not on PATH
ADB_SEARCH_PATHS = [
    os.path.expanduser("~/Library/Android/sdk/platform-tools/adb"),
    "/opt/homebrew/bin/adb",
    "/usr/local/bin/adb",
    os.path.expanduser("~/Android/Sdk/platform-tools/adb"),
    os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"),
    r"C:\Program Files (x86)\Android\android-sdk\platform-tools\adb.exe",
]


def adb_install_hint() -> str:
    """The platform's one-line command for installing adb."""
    if sys.platform == 'win32':
        return "winget install Google.PlatformTools"
    if sys.platform == 'darwin':
        return "brew install --cask android-platform-tools"
    return "sudo apt install adb"


def find_adb() -> str | None:
    """Locate the adb executable, preferring one already on PATH."""
    found = shutil.which("adb")
    if found:
        return found
    for candidate in ADB_SEARCH_PATHS:
        if os.path.exists(candidate):
            return candidate
    return None


def is_adb_available() -> bool:
    return find_adb() is not None


def _run_adb(args: list[str], timeout: float = 10.0) -> str:
    """Run an adb command and return stdout, or '' on failure."""
    adb = find_adb()
    if not adb:
        return ""
    try:
        result = subprocess.run(
            [adb] + args, capture_output=True, text=True, timeout=timeout,
            creationflags=(subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0),
        )
        return result.stdout
    except Exception as e:
        logger.debug("adb %s failed: %s", " ".join(args), e)
        return ""


def scan_adb_devices(include_unauthorized: bool = False) -> list[dict]:
    """
    List devices reachable over ADB.

    Returns dicts with serial, model, product and state, e.g.
    {'serial': '0123456789ABCD', 'model': 'DJI_RC_Pro_Enterprise',
     'product': 'rm510', 'state': 'device'}

    A controller that has not had its USB-debugging prompt accepted shows up
    with state 'unauthorized'. Those are excluded by default because they
    cannot be streamed, but the UI asks for them so it can tell the user to
    accept the prompt instead of quietly dropping to the slow DUML path.

    Any Android device is listed, a phone included. ADBJoystickTransport.open()
    is what tells a controller apart, by looking for its joystick node.
    """
    out = _run_adb(["devices", "-l"], timeout=8.0)
    devices = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        state = parts[1]
        if state != "device" and not (include_unauthorized and state == "unauthorized"):
            continue
        info = {'serial': parts[0], 'model': '', 'product': '', 'state': state}
        for token in parts[2:]:
            if token.startswith("model:"):
                info['model'] = token[6:]
            elif token.startswith("product:"):
                info['product'] = token[8:]
        devices.append(info)
    return devices


UNAUTHORIZED_HELP = (
    "The controller is connected over USB but has not authorised this computer "
    "for debugging, so its real-time joystick device cannot be read.\n\n"
    "On the controller screen:\n"
    "1. Settings -> About -> tap the build number until developer mode turns on\n"
    "2. Settings -> Developer options -> enable USB debugging\n"
    "3. Replug the cable and tap Allow on the 'Allow USB debugging?' prompt\n"
    "   (tick 'Always allow from this computer')\n\n"
    "Without it the app falls back to the DUML transport, whose stick register "
    "only refreshes about once per second."
)


def find_joystick_node(serial: str | None = None) -> str | None:
    """
    Find the joystick event node by reading /proc/bus/input/devices.

    Matches on the known DJI name first, then falls back to any device whose
    ABS bitmask covers the six analog axes (0x3f).
    """
    args = (["-s", serial] if serial else []) + ["shell", "cat", "/proc/bus/input/devices"]
    out = _run_adb(args, timeout=8.0)
    if not out:
        return None

    fallback = None
    for block in out.split("\n\n"):
        name_match = re.search(r'N: Name="([^"]*)"', block)
        handler_match = re.search(r'H: Handlers=([^\n]*)', block)
        if not name_match or not handler_match:
            continue
        event_match = re.search(r'\b(event\d+)\b', handler_match.group(1))
        if not event_match:
            continue
        node = f"/dev/input/{event_match.group(1)}"
        name = name_match.group(1)

        if name in JOYSTICK_NAMES:
            logger.info("Found joystick node %s (%s)", node, name)
            return node

        # The mask is printed as one or more words, most significant first, so
        # ABS_X..ABS_RZ (bits 0-5) are always in the last one.
        abs_match = re.search(r'B: ABS=([0-9a-fA-F ]+)', block)
        words = abs_match.group(1).split() if abs_match else []
        if words and fallback is None and int(words[-1], 16) & 0x3F == 0x3F:
            fallback = (node, name)

    if fallback:
        logger.info("Using joystick node %s (%s) by axis signature", *fallback)
        return fallback[0]
    return None


# Devices whose events are noise for our purposes
IGNORED_DEVICE_NAMES = ("himax-touchscreen", "qti-haptics")


def find_ignored_nodes(serial: str | None = None) -> set[str]:
    """Event nodes to drop outright, such as the touchscreen."""
    args = (["-s", serial] if serial else []) + ["shell", "cat", "/proc/bus/input/devices"]
    out = _run_adb(args, timeout=8.0)
    ignored = set()
    for block in out.split("\n\n"):
        name_match = re.search(r'N: Name="([^"]*)"', block)
        handler_match = re.search(r'H: Handlers=([^\n]*)', block)
        if not name_match or not handler_match:
            continue
        if name_match.group(1) not in IGNORED_DEVICE_NAMES:
            continue
        event_match = re.search(r'\b(event\d+)\b', handler_match.group(1))
        if event_match:
            ignored.add(f"/dev/input/{event_match.group(1)}")
    return ignored


def _axis_to_raw(value: int) -> int:
    """Map a signed 16-bit evdev axis onto the app's 364..1684 raw range."""
    normalized = max(-1.0, min(1.0, value / 32767.0))
    return int(round(RAW_CENTER + normalized * RAW_SPAN))


def _byte_axis_to_raw(value: int) -> int:
    """Map an unsigned 0..255 evdev axis (the dials) onto the raw range."""
    normalized = max(-1.0, min(1.0, (value - 127.5) / 127.5))
    return int(round(RAW_CENTER + normalized * RAW_SPAN))


class ADBJoystickTransport:
    """
    Streams `getevent` from the controller's joystick node and turns it into the
    raw stick dictionary the input pipeline already understands.

    Callbacks:
        on_data(dict)   fired once per EV_SYN frame with the current state
        on_error(str)   fired when the stream dies
    """

    # Multi-device getevent output: "/dev/input/event6: 0003 0000 ffff8000"
    _LINE_RE = re.compile(
        r'^(/dev/input/event\d+):\s*([0-9a-fA-F]{1,4})\s+([0-9a-fA-F]{1,4})\s+([0-9a-fA-F]{1,8})\s*$'
    )

    def __init__(self):
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._serial: str | None = None
        self._node: str | None = None
        self._ignored_nodes: set[str] = set()
        self._model = ""

        # Current axis values in the app's raw range
        self._axes = {
            'left_h': RAW_CENTER, 'left_v': RAW_CENTER,
            'right_h': RAW_CENTER, 'right_v': RAW_CENTER,
            'camera': RAW_CENTER, 'scroll': RAW_CENTER,
        }
        self._buttons: dict[int, bool] = {}
        self._hat = {'x': 0, 'y': 0}

        # Newest complete frame. The lock keeps on_data from running in the
        # reader and in repeat_last_frame() at the same time.
        self._last_frame: dict | None = None
        self._emit_lock = threading.Lock()

        self.on_data = None
        self.on_error = None

    @property
    def is_open(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def port(self) -> str:
        return f"ADB:{self._model or self._serial or '?'}"

    @property
    def model_name(self) -> str:
        return self._model or "DJI Controller (ADB)"

    def open(self, serial: str | None = None) -> None:
        """Start streaming. Raises ConnectionError if the device isn't usable."""
        adb = find_adb()
        if not adb:
            raise ConnectionError(
                f"adb not found. Install Android platform-tools "
                f"({adb_install_hint()}) so the app can read "
                f"the controller's joystick device."
            )

        devices = scan_adb_devices()
        if not devices:
            if scan_adb_devices(include_unauthorized=True):
                raise ConnectionError(UNAUTHORIZED_HELP)
            raise ConnectionError(
                "No controller visible over ADB.\n\n"
                "On the controller: Settings -> About -> tap the build number until "
                "developer mode turns on, then enable USB debugging and accept the "
                "authorisation prompt when the cable is plugged in."
            )

        if serial:
            devices = [d for d in devices if d['serial'] == serial]
            if not devices:
                raise ConnectionError(f"Controller {serial} is not connected over ADB.")

        # Take the first device that has a joystick: a phone plugged into the
        # same computer is an ADB device too and may be listed first.
        self._node = None
        for match in devices:
            self._node = find_joystick_node(match['serial'])
            if self._node:
                self._serial = match['serial']
                self._model = match['model'].replace('_', ' ') or match['product']
                break
        if not self._node:
            # The devices that answered may be phones, with the controller still
            # waiting for its debugging prompt
            if any(d['state'] == 'unauthorized'
                   for d in scan_adb_devices(include_unauthorized=True)):
                raise ConnectionError(UNAUTHORIZED_HELP)
            raise ConnectionError(
                "Could not find the joystick input device on the controller. "
                "Expected an entry named 'DJI embedded joystick' in "
                "/proc/bus/input/devices."
            )

        # Stream every input device, not just the joystick node: on some units
        # (RC Pro Enterprise) buttons such as C1/C2 are wired to a different
        # node than the gimbals. exec-out avoids the pty layer, so events
        # arrive unbuffered.
        self._ignored_nodes = find_ignored_nodes(self._serial)
        cmd = [adb, "-s", self._serial, "exec-out", "getevent"]
        self._proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            bufsize=1, text=True,
            creationflags=(subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0),
        )
        self._stop.clear()
        self._thread = threading.Thread(target=self._reader, daemon=True, name="ADBJoystick")
        self._thread.start()
        logger.info("ADB joystick stream open: %s on %s", self._model, self._node)

    def close(self):
        """Stop the stream and reap the adb process."""
        self._stop.set()
        if self._proc:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=2.0)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _reader(self):
        """Parse the getevent stream and fire on_data once per EV_SYN frame."""
        assert self._proc is not None and self._proc.stdout is not None
        dirty = False
        try:
            for line in self._proc.stdout:
                if self._stop.is_set():
                    break
                match = self._LINE_RE.match(line.strip())
                if not match:
                    continue
                node = match.group(1)
                if node in self._ignored_nodes:
                    continue
                ev_type = int(match.group(2), 16)
                code = int(match.group(3), 16)
                value = int(match.group(4), 16)

                if ev_type == EV_ABS:
                    # Axes only count from the gimbal node
                    if node == self._node and self._apply_abs(code, value):
                        dirty = True
                elif ev_type == EV_KEY:
                    if value in (0, 1):
                        self._buttons[code] = bool(value)
                        dirty = True
                elif ev_type == EV_SYN and dirty:
                    dirty = False
                    with self._emit_lock:
                        self._last_frame = self._snapshot()
                        if self.on_data:
                            self.on_data(self._last_frame)
        except Exception as e:
            if not self._stop.is_set() and self.on_error:
                self.on_error(f"ADB joystick stream ended: {e}")
            return

        if not self._stop.is_set() and self.on_error:
            self.on_error("ADB joystick stream closed — controller disconnected?")

    def repeat_last_frame(self, callback):
        """
        Hand the newest frame to callback again.

        getevent only reports changes, while smoothing, the scroll buttons and
        the display expect a steady stream of samples, as DUML polling gives.
        """
        with self._emit_lock:
            if self._last_frame is not None and self.is_open:
                callback(self._last_frame)

    def _apply_abs(self, code: int, value: int) -> bool:
        """Store one absolute axis. Returns True if it belongs to a mapped axis."""
        # getevent prints raw hex, so signed axes arrive as two's complement
        if code in (ABS_HAT0X, ABS_HAT0Y):
            signed = value - 0x100000000 if value > 0x7FFFFFFF else value
            self._hat['x' if code == ABS_HAT0X else 'y'] = max(-1, min(1, signed))
            return True

        if code in (ABS_X, ABS_Y, ABS_RX, ABS_RY):
            signed = value - 0x100000000 if value > 0x7FFFFFFF else value
            raw = _axis_to_raw(signed)
        elif code in (ABS_Z, ABS_RZ):
            raw = _byte_axis_to_raw(value)
        else:
            return False

        mapping = {
            ABS_X: 'left_h', ABS_Y: 'left_v',
            ABS_RX: 'right_h', ABS_RY: 'right_v',
            ABS_Z: 'camera', ABS_RZ: 'scroll',
        }
        self._axes[mapping[code]] = raw
        return True

    def _snapshot(self) -> dict:
        """Build the raw dictionary the input pipeline consumes."""
        data = dict(self._axes)
        pressed = self._buttons

        # Named sources, matching what each control actually is on the hardware
        data['photo'] = pressed.get(BTN_TR, False)
        data['video'] = pressed.get(BTN_TL, False)
        data['stick_press'] = pressed.get(BTN_THUMBL, False)
        data['side_round'] = pressed.get(BTN_A, False)
        data['side_arrow'] = pressed.get(KEY_BACK, False)

        # 5-way directions
        data['hat_left'] = self._hat['x'] < 0
        data['hat_right'] = self._hat['x'] > 0
        data['hat_up'] = self._hat['y'] < 0
        data['hat_down'] = self._hat['y'] > 0

        # Not reachable on smart controllers, kept so downstream code is uniform
        data['c1'] = False
        data['c2'] = False
        data['fn'] = False

        data['btn_raw'] = sum(
            1 << i for i, key in enumerate((
                'photo', 'video', 'stick_press', 'side_round', 'side_arrow',
                'hat_up', 'hat_down', 'hat_left', 'hat_right',
            )) if data[key]
        )
        return data
