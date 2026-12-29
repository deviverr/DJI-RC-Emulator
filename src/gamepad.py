"""
Virtual gamepad manager with a pluggable platform backend.

  Windows : vgamepad / ViGEm  -> virtual Xbox 360 controller or DualShock 4
  macOS   : IOHIDUserDevice   -> virtual HID gamepad (see gamepad_macos.py)
  other   : unavailable       -> app still runs as a stick visualiser

Receives processed stick/button values and feeds them to the active backend.
"""
import logging
import sys
import threading
import time

from src import pads
from src.config_manager import DEFAULT_CONFIG
from src.input_processor import STICK_DIRECTIONS

# --- Windows backend: vgamepad / ViGEm -------------------------------------
try:
    import vgamepad as vg
    VGAMEPAD_AVAILABLE = True
except ImportError:
    VGAMEPAD_AVAILABLE = False
except Exception:
    # ViGEm bus driver not installed
    VGAMEPAD_AVAILABLE = False

# --- macOS backend: IOHIDUserDevice ----------------------------------------
try:
    from src.gamepad_macos import (
        MacVirtualGamepad, BridgeGamepad, find_bridge_binary,
        BUTTON_BITS, MACOS_AVAILABLE, input_control_allowed, ask_for_input_control,
    )
except Exception:  # pragma: no cover - import guard
    MacVirtualGamepad = None
    BridgeGamepad = None
    find_bridge_binary = lambda: None
    BUTTON_BITS = {}
    MACOS_AVAILABLE = False

# Name of the backend that will be used on this platform:
# "vigem", "machid" or "" when no virtual gamepad is possible.
if sys.platform == 'win32' and VGAMEPAD_AVAILABLE:
    BACKEND = "vigem"
elif sys.platform == 'darwin' and MACOS_AVAILABLE and MacVirtualGamepad is not None:
    BACKEND = "machid"
else:
    BACKEND = ""

# Kept for backwards compatibility with existing imports (main.py, wizard).
GAMEPAD_AVAILABLE = bool(BACKEND)

logger = logging.getLogger(__name__)

# Button mapping names used in config
XBOX_BUTTONS = {
    'A': 'XUSB_GAMEPAD_A',
    'B': 'XUSB_GAMEPAD_B',
    'X': 'XUSB_GAMEPAD_X',
    'Y': 'XUSB_GAMEPAD_Y',
    'LB': 'XUSB_GAMEPAD_LEFT_SHOULDER',
    'RB': 'XUSB_GAMEPAD_RIGHT_SHOULDER',
    'Back': 'XUSB_GAMEPAD_BACK',
    'Start': 'XUSB_GAMEPAD_START',
    'LS': 'XUSB_GAMEPAD_LEFT_THUMB',
    'RS': 'XUSB_GAMEPAD_RIGHT_THUMB',
    'Guide': 'XUSB_GAMEPAD_GUIDE',
    'DPad Up': 'XUSB_GAMEPAD_DPAD_UP',
    'DPad Down': 'XUSB_GAMEPAD_DPAD_DOWN',
    'DPad Left': 'XUSB_GAMEPAD_DPAD_LEFT',
    'DPad Right': 'XUSB_GAMEPAD_DPAD_RIGHT',
}

# The same on a DualShock 4, without the D-pad, and Guide, which is apart there
DS4_BUTTONS = {
    'A': 'DS4_BUTTON_CROSS', 'B': 'DS4_BUTTON_CIRCLE',
    'X': 'DS4_BUTTON_SQUARE', 'Y': 'DS4_BUTTON_TRIANGLE',
    'LB': 'DS4_BUTTON_SHOULDER_LEFT', 'RB': 'DS4_BUTTON_SHOULDER_RIGHT',
    'Back': 'DS4_BUTTON_SHARE', 'Start': 'DS4_BUTTON_OPTIONS',
    'LS': 'DS4_BUTTON_THUMB_LEFT', 'RS': 'DS4_BUTTON_THUMB_RIGHT',
}

# RC inputs that can be mapped to buttons
RC_BUTTON_SOURCES = [
    'camera_up',      # Left dial past threshold, up
    'camera_down',    # Left dial past threshold, down
    'photo',          # Shutter button
    'video',          # Record button
    'stick_press',    # 5-way stick pressed in (smart controllers)
    'side_round',     # Round side button (smart controllers)
    'side_arrow',     # Arrow side button (smart controllers)
    'hat_up',         # 5-way stick up (smart controllers)
    'hat_down',       # 5-way stick down
    'hat_left',       # 5-way stick left
    'hat_right',      # 5-way stick right
    'scroll_up',      # Right dial past threshold, up
    'scroll_down',    # Right dial past threshold, down
    *STICK_DIRECTIONS,
]


def unavailable_message() -> str:
    """Explain why no virtual gamepad can be created on this platform."""
    if sys.platform == 'win32':
        return (
            "vgamepad not available. Install the ViGEm Bus Driver from "
            "https://github.com/nefarius/ViGEmBus/releases and run: pip install vgamepad"
        )
    if sys.platform == 'darwin':
        return (
            "Virtual gamepad backend unavailable on this macOS build. "
            "The RC will still connect and the live view will work."
        )
    return (
        "No virtual gamepad backend for this platform. "
        "The RC will still connect and the live view will work."
    )


def get_vigem_button(name: str):
    """Get the vgamepad button constant by config name."""
    if not VGAMEPAD_AVAILABLE:
        return None
    attr_name = XBOX_BUTTONS.get(name)
    if attr_name:
        return getattr(vg.XUSB_BUTTON, attr_name, None)
    return None


class VirtualGamepad:
    """
    Manages the virtual gamepad.

    No background threads — call push() directly from the RC data callback, so
    every RC packet reaches the gamepad.
    """

    def __init__(self):
        self._gamepad = None
        self._initialized = False
        self.kind = 'xbox'                  # a key of pads.PADS
        self._made_kind = None              # the one made, or tried, last
        self._lock = threading.Lock()       # samples come from the RC thread

        # Button mapping: rc_source -> xbox_button_name
        self.button_map = dict(DEFAULT_CONFIG['button_mapping'])

        # macOS: the user still has to allow the app under Accessibility
        self.needs_permission = False

        # Callback for gamepad status
        self.on_error = None

    @property
    def is_available(self) -> bool:
        return GAMEPAD_AVAILABLE

    @property
    def backend(self) -> str:
        """Active backend name: "vigem", "machid" or "" when unavailable."""
        return BACKEND

    @property
    def is_initialized(self) -> bool:
        return self._initialized

    def initialize(self) -> bool:
        """Create the virtual gamepad using this platform's backend."""
        if not GAMEPAD_AVAILABLE:
            if self.on_error:
                self.on_error(unavailable_message())
            return False

        self._made_kind = self.kind
        try:
            if BACKEND == "vigem":
                self._gamepad = vg.VDS4Gamepad() if self.kind == 'ds4' else vg.VX360Gamepad()
                self._gamepad.reset()
                self._gamepad.update()
                time.sleep(0.5)  # Allow Windows to recognize the device
                logger.info("Virtual gamepad created (ViGEm, %s)", self.kind)
            else:
                self._gamepad = self._open_macos_gamepad()
            self._initialized = True
            return True
        except Exception as e:
            self._gamepad = None
            if self.on_error:
                self.on_error(f"Failed to create virtual gamepad: {e}")
            return False

    def switch_kind(self) -> bool:
        """Replace the gamepad if another kind has been chosen. True if it did try."""
        if self._made_kind in (None, self.kind) or self.needs_permission:
            return False
        with self._lock:
            self.stop()
            self._gamepad = None        # ViGEm unplugs it when the object goes
        self.initialize()
        return True

    def retry_after_permission(self) -> bool:
        """Once the user has allowed the gamepad, try again. True if it did try."""
        if not self.needs_permission or not input_control_allowed():
            return False
        self.needs_permission = False
        self.initialize()
        return True

    def _open_macos_gamepad(self):
        """
        Bring up the virtual gamepad on macOS.

        Two routes, in order of preference:
          1. Directly, if this process itself carries the virtual-HID
             entitlement — no helper, no extra process.
          2. Through the signed bridge app built by the Xcode project, which
             can carry the entitlement and its provisioning profile even when
             this app cannot.
        """
        direct_error = None
        try:
            device = MacVirtualGamepad(self.kind)
            device.open()
            logger.info("Virtual HID gamepad created directly (IOHIDUserDevice)")
            return device
        except Exception as e:
            direct_error = e

        if BridgeGamepad is not None and find_bridge_binary():
            device = BridgeGamepad(kind=self.kind)
            try:
                device.open()
            except RuntimeError as e:
                # The bridge cannot tell a missing permission from a bad
                # signature, but it does say when macOS is too old for it.
                if 'requires macOS' in str(e) or input_control_allowed():
                    raise
                logger.warning("Bridge: %s", e)
                self.needs_permission = True
                ask_for_input_control()
                raise RuntimeError(
                    "macOS needs your permission: turn on DJI RC Emulator in System "
                    "Settings → Privacy & Security → Accessibility."
                ) from None
            logger.info("Virtual HID gamepad created via signed bridge")
            return device

        raise direct_error or RuntimeError("No virtual gamepad route available")

    def stop(self):
        """Reset / tear down the controller on shutdown."""
        if not self._gamepad:
            return
        try:
            if BACKEND == "vigem":
                self._gamepad.reset()
                self._gamepad.update()
            else:
                self._gamepad.close()
        except Exception:
            pass
        self._initialized = False

    def push(self, processed: dict):
        """
        Set axes + buttons from processed RC data and push to the backend.

        Called directly from the RC data callback — no threading, no locks.
        """
        with self._lock:
            if not self._initialized or not self._gamepad:
                return
            try:
                if BACKEND != "vigem":
                    self._push_machid(processed)
                elif self._made_kind == 'ds4':
                    self._push_ds4(processed)
                else:
                    self._push_vigem(processed)
            except Exception as e:
                logger.error("Gamepad push error: %s", e)

    def _pressed(self, processed: dict) -> tuple[set[str], int, int]:
        """The Xbox buttons to press, and both triggers from 0 to 255."""
        names = {name for source, name in self.button_map.items() if processed.get(source)}
        return (names, 255 if 'LT' in names else processed.get('left_trigger', 0),
                255 if 'RT' in names else processed.get('right_trigger', 0))

    def _push_vigem(self, processed: dict):
        """Windows path — ViGEm virtual Xbox 360 controller."""
        names, left_trigger, right_trigger = self._pressed(processed)
        self._gamepad.left_joystick(
            processed.get('gamepad_left_x', 0),
            processed.get('gamepad_left_y', 0),
        )
        self._gamepad.right_joystick(
            processed.get('gamepad_right_x', 0),
            processed.get('gamepad_right_y', 0),
        )
        self._gamepad.left_trigger(
            max(0, min(255, left_trigger))
        )
        self._gamepad.right_trigger(
            max(0, min(255, right_trigger))
        )

        # Buttons: release all, then press active ones
        for xbox_name in XBOX_BUTTONS:
            btn = get_vigem_button(xbox_name)
            if btn is not None:
                self._gamepad.release_button(btn)

        for xbox_name in names:
            btn = get_vigem_button(xbox_name)
            if btn is not None:
                self._gamepad.press_button(btn)

        self._gamepad.update()

    def _push_ds4(self, processed: dict):
        """Windows path — ViGEm virtual DualShock 4. Sticks from 0 to 255, up is 0."""
        names, left_trigger, right_trigger = self._pressed(processed)

        def stick(name, sign=1):
            return max(0, min(255, (sign * processed.get(name, 0) + 32768) >> 8))
        pad = self._gamepad
        pad.left_joystick(stick('gamepad_left_x'), stick('gamepad_left_y', -1))
        pad.right_joystick(stick('gamepad_right_x'), stick('gamepad_right_y', -1))
        pad.left_trigger(max(0, min(255, left_trigger)))
        pad.right_trigger(max(0, min(255, right_trigger)))
        pressed = {button for name, button in DS4_BUTTONS.items() if name in names}
        pressed |= {button for button, value in (('DS4_BUTTON_TRIGGER_LEFT', left_trigger),
                                                 ('DS4_BUTTON_TRIGGER_RIGHT', right_trigger)) if value > 0}
        for button in (*DS4_BUTTONS.values(), 'DS4_BUTTON_TRIGGER_LEFT', 'DS4_BUTTON_TRIGGER_RIGHT'):
            (pad.press_button if button in pressed else pad.release_button)(getattr(vg.DS4_BUTTONS, button))
        ps = vg.DS4_SPECIAL_BUTTONS.DS4_SPECIAL_BUTTON_PS
        (pad.press_special_button if 'Guide' in names else pad.release_special_button)(ps)
        down_up = ('DPad Down' in names) - ('DPad Up' in names)
        side = {1: 'EAST', -1: 'WEST'}.get(('DPad Right' in names) - ('DPad Left' in names), '')
        direction = {1: 'SOUTH', -1: 'NORTH'}.get(down_up, '') + side
        pad.directional_pad(getattr(vg.DS4_DPAD_DIRECTIONS, f"DS4_BUTTON_DPAD_{direction or 'NONE'}"))
        pad.update()

    def _push_machid(self, processed: dict):
        """macOS path — one HID input report per update."""
        names, left_trigger, right_trigger = self._pressed(processed)
        buttons = sum(1 << BUTTON_BITS[name] for name in names if name in BUTTON_BITS)

        # Up is positive in the app and in XInput, but negative on a HID Y axis
        self._gamepad.send(
            processed.get('gamepad_left_x', 0),
            -processed.get('gamepad_left_y', 0),
            processed.get('gamepad_right_x', 0),
            -processed.get('gamepad_right_y', 0),
            left_trigger,
            right_trigger,
            buttons,
        )

    def load_from_config(self, config: dict):
        """Load button mapping from config (merges with defaults so scroll etc. aren't lost)."""
        self.kind = pads.from_config(config)
        mapping = config.get('button_mapping', {})
        if mapping:
            merged = dict(self.button_map)
            merged.update(mapping)
            self.button_map = merged

    def save_to_config(self) -> dict:
        """Export button mapping to config dict."""
        return {
            'button_mapping': dict(self.button_map),
        }
