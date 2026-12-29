"""
Virtual gamepad manager with a pluggable platform backend.

  Windows : vgamepad / ViGEm  -> virtual Xbox 360 controller
  macOS   : IOHIDUserDevice   -> virtual HID gamepad (see gamepad_macos.py)
  other   : unavailable       -> app still runs as a stick visualiser

Receives processed stick/button values and feeds them to the active backend.
"""
import logging
import sys
import time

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
    Manages a virtual Xbox 360 controller via ViGEm.

    No background threads — call push() directly from the RC data callback.
    This eliminates lock contention and ensures every RC packet reaches ViGEm.
    """

    def __init__(self):
        self._gamepad = None
        self._initialized = False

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

        try:
            if BACKEND == "vigem":
                self._gamepad = vg.VX360Gamepad()
                self._gamepad.reset()
                self._gamepad.update()
                time.sleep(0.5)  # Allow Windows to recognize the device
                logger.info("Virtual Xbox 360 gamepad created (ViGEm)")
            else:
                self._gamepad = self._open_macos_gamepad()
            self._initialized = True
            return True
        except Exception as e:
            self._gamepad = None
            if self.on_error:
                self.on_error(f"Failed to create virtual gamepad: {e}")
            return False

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
            device = MacVirtualGamepad()
            device.open()
            logger.info("Virtual HID gamepad created directly (IOHIDUserDevice)")
            return device
        except Exception as e:
            direct_error = e

        if BridgeGamepad is not None and find_bridge_binary():
            device = BridgeGamepad()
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
        if not self._initialized or not self._gamepad:
            return
        try:
            if BACKEND == "vigem":
                self._push_vigem(processed)
            else:
                self._push_machid(processed)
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
