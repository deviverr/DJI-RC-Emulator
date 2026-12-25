"""
Configuration manager for DJI RC Emulator.
Loads/saves settings as JSON. Provides defaults for all values.
"""
import copy
import json
import logging
import os
import sys

logger = logging.getLogger(__name__)

DEFAULT_CONFIG = {
    "port_override": None,
    "auto_connect": True,               # connect to the RC on launch
    "poll_interval_ms": 5,
    "reconnect_interval_s": 2.0,
    "gamepad_update_rate_hz": 125,
    "rc_model_override": None,          # None | "38-byte" | "32-byte"
    "custom_usb_pids": [],              # list of hex-string or int PIDs
    "axes": {
        "right_h": {"expo": 0.0, "rate": 1.0, "deadzone": 0.02, "inverted": False},
        "right_v": {"expo": 0.0, "rate": 1.0, "deadzone": 0.02, "inverted": False},
        "left_h":  {"expo": 0.0, "rate": 1.0, "deadzone": 0.02, "inverted": False},
        "left_v":  {"expo": 0.0, "rate": 1.0, "deadzone": 0.02, "inverted": False},
    },
    "smoothing": {
        "right_h": 0.0,
        "right_v": 0.0,
        "left_h": 0.0,
        "left_v": 0.0,
    },
    "trigger_mapping": {
        "lt_axis": None,                # None | axis name string
        "rt_axis": None,
    },
    "axis_mapping": {
        "gamepad_left_x": "left_h",
        "gamepad_left_y": "left_v",
        "gamepad_right_x": "right_h",
        "gamepad_right_y": "right_v",
    },
    # RC input -> Xbox button name, "" = not mapped
    "button_mapping": {
        "camera_up": "Y",
        "camera_down": "B",
        "photo": "A",
        "video": "X",
        "stick_press": "LS",
        "side_round": "LB",
        "side_arrow": "RB",
        "hat_up": "DPad Up",
        "hat_down": "DPad Down",
        "hat_left": "DPad Left",
        "hat_right": "DPad Right",
        "scroll_up": "Start",
        "scroll_down": "Back",
        "c1": "LB",
        "c2": "RB",
        "fn": "Back",
    },
    "camera_button_threshold": 0.8,
    "profiles": {},                     # name -> config snapshot
    "active_profile": "default",
    "window": {
        "width": 780,
        "height": 580,
        "x": None,
        "y": None,
    },
}


APP_DIR_NAME = "DJI RC Emulator"


def user_data_dir() -> str:
    """
    Per-user writable directory for config and state.

    macOS   : ~/Library/Application Support/DJI RC Emulator
    Windows : %APPDATA%\\DJI RC Emulator
    other   : $XDG_CONFIG_HOME/dji-rc-emulator (or ~/.config/...)

    App bundles on macOS are read-only, so state can't live next to the binary.
    """
    if sys.platform == 'darwin':
        base = os.path.expanduser("~/Library/Application Support")
    elif sys.platform == 'win32':
        base = os.environ.get('APPDATA') or os.path.expanduser("~")
    else:
        base = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser("~/.config")
        return os.path.join(base, "dji-rc-emulator")
    return os.path.join(base, APP_DIR_NAME)


def deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base, returning a new dict."""
    result = dict(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


class ConfigManager:
    """
    Manages application configuration with JSON persistence.
    Missing keys get filled with defaults on load.
    """

    def __init__(self, config_path: str = None):
        if config_path is None:
            # Prefer an existing config.json next to the source tree (dev/portable
            # use), otherwise fall back to the per-user data directory.
            app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            local_path = os.path.join(app_dir, "config.json")
            if os.path.exists(local_path) and not getattr(sys, 'frozen', False):
                config_path = local_path
            else:
                config_path = os.path.join(user_data_dir(), "config.json")
        self._path = config_path
        self._config = copy.deepcopy(DEFAULT_CONFIG)

    @property
    def path(self) -> str:
        return self._path

    @property
    def config(self) -> dict:
        return self._config

    def load(self) -> dict:
        """Load config from disk, merging with defaults for missing keys."""
        if os.path.exists(self._path):
            try:
                with open(self._path, 'r', encoding='utf-8') as f:
                    loaded = json.load(f)
                if not isinstance(loaded, dict):
                    raise ValueError("top level is not an object")
                self._config = deep_merge(copy.deepcopy(DEFAULT_CONFIG), loaded)
                logger.info("Config loaded from %s", self._path)
            except (ValueError, OSError) as e:   # bad JSON or bad encoding
                logger.warning("Failed to load config (%s), using defaults", e)
                self._config = copy.deepcopy(DEFAULT_CONFIG)
        else:
            logger.info("No config file found, using defaults")
            self._config = copy.deepcopy(DEFAULT_CONFIG)
            self.save()  # Create the default config file
        return self._config

    def save(self):
        """Save current config to disk."""
        try:
            os.makedirs(os.path.dirname(self._path) or '.', exist_ok=True)
            with open(self._path, 'w', encoding='utf-8') as f:
                json.dump(self._config, f, indent=2)
            logger.debug("Config saved to %s", self._path)
        except IOError as e:
            logger.error("Failed to save config: %s", e)

    def get(self, key: str, default=None):
        """Get a top-level config value."""
        return self._config.get(key, default)

    def set(self, key: str, value):
        """Set a top-level config value and save."""
        self._config[key] = value
        self.save()

    def update(self, updates: dict):
        """Merge updates into config and save."""
        self._config = deep_merge(self._config, updates)
        if 'profiles' in updates:   # merging would bring deleted profiles back
            self._config['profiles'] = updates['profiles']
        self.save()

    def reset(self):
        """Reset config to defaults and save."""
        self._config = copy.deepcopy(DEFAULT_CONFIG)
        self.save()
