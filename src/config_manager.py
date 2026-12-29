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
    "controller_model": "auto",         # auto | a key of controllers.NAMES
    "last_controller": {"kind": "rc", "transport": ""},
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
    # RC input -> what it does, "" = nothing. See assignments.py for the format.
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
        "left_stick_up": "",
        "left_stick_down": "",
        "left_stick_left": "",
        "left_stick_right": "",
        "right_stick_up": "",
        "right_stick_down": "",
        "right_stick_left": "",
        "right_stick_right": "",
    },
    "gamepad_type": "xbox",             # what games see, a key of pads.PADS
    "camera_button_threshold": 0.8,     # turn of a dial that counts as a press
    "stick_button_threshold": 0.6,      # the same for a stick
    "profiles": {},                     # name -> config snapshot
    "active_profile": "default",
    "profiles_follow_edits": True,      # see ConfigManager._adopt_old_profiles
    "theme": "system",                  # system | light | dark
    "detailed_log": False,
    "window": {
        "width": 1040,
        "height": 740,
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


def _is_number(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and abs(value) <= 1_000_000)        # not NaN or infinite either


def _repaired(value, default):
    """The value, with defaults wherever its type would break the app."""
    if isinstance(default, dict):
        if not isinstance(value, dict):
            return copy.deepcopy(default)
        only_texts = default and all(isinstance(item, str) for item in default.values())
        return {key: _repaired(item, default[key]) if key in default else item
                for key, item in value.items()
                if key in default or not only_texts or isinstance(item, str)}
    if default is None:                 # nothing chosen, or the name of something
        return value if isinstance(value, str) else None
    if isinstance(default, str) and value is None:
        return ""                       # an axis or button switched off by hand
    if isinstance(default, (bool, str, list)):
        return value if isinstance(value, type(default)) else copy.deepcopy(default)
    if isinstance(default, (int, float)):
        return value if _is_number(value) else default
    return value


# What a profile remembers. The rest belongs to the computer, not to a game.
PROFILE_KEYS = ('axes', 'smoothing', 'axis_mapping', 'button_mapping',
                'trigger_mapping', 'camera_button_threshold', 'stick_button_threshold',
                'gamepad_type')

# Came with 1.4. A profile from before has the defaults of these, not what another
# profile uses: its sticks would start to type.
NEW_IN_PROFILES = {
    'gamepad_type': DEFAULT_CONFIG['gamepad_type'],
    'stick_button_threshold': DEFAULT_CONFIG['stick_button_threshold'],
    'button_mapping': {key: "" for key in DEFAULT_CONFIG['button_mapping'] if '_stick_' in key},
}


def profile_snapshot(config: dict) -> dict:
    """The current settings in the form a profile stores them."""
    return copy.deepcopy({key: config[key] for key in PROFILE_KEYS if key in config})


def with_profile(config: dict, name: str) -> dict:
    """
    The config after switching to a profile; a new name starts as a copy.

    A profile follows the edits made while it is active, so the settings in use
    are first stored under the old name.
    """
    result = copy.deepcopy(config)
    profiles = result.setdefault('profiles', {})
    profiles[result.get('active_profile', 'default')] = profile_snapshot(config)
    chosen = profiles.setdefault(name, profile_snapshot(config))
    # Profiles from older versions lack newer settings: keep the current ones
    result = deep_merge(result, {k: v for k, v in chosen.items() if k in PROFILE_KEYS})
    result['active_profile'] = name
    return copy.deepcopy(result)


def without_profile(config: dict, name: str) -> dict:
    """The config after deleting a profile. The active one hands over to another."""
    result = copy.deepcopy(config)
    if name == result.get('active_profile'):
        others = sorted(set(result.get('profiles', {})) - {name})
        if not others:
            return result
        result = with_profile(result, others[0])
    result.get('profiles', {}).pop(name, None)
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
                self._config = _repaired(deep_merge(copy.deepcopy(DEFAULT_CONFIG), loaded),
                                         DEFAULT_CONFIG)
                self._config['active_profile'] = self._config['active_profile'] or "default"
                window = loaded.get('window')
                for key in ('x', 'y'):      # numbers, although the default is None
                    place = window.get(key) if isinstance(window, dict) else None
                    self._config['window'][key] = place if _is_number(place) else None
                self._config['custom_usb_pids'] = [
                    number for number in self._config['custom_usb_pids']
                    if isinstance(number, str) or type(number) is int]
                self._config['profiles'] = {
                    name: deep_merge(copy.deepcopy(NEW_IN_PROFILES),
                                     _repaired(profile, {k: DEFAULT_CONFIG[k] for k in PROFILE_KEYS}))
                    for name, profile in self._config['profiles'].items() if isinstance(profile, dict)}
                if 'profiles_follow_edits' not in loaded:
                    self._adopt_old_profiles()
                logger.info("Config loaded from %s", self._path)
            except (ValueError, OSError) as e:   # bad JSON or bad encoding
                logger.warning("Failed to load config (%s), using defaults", e)
                self._config = copy.deepcopy(DEFAULT_CONFIG)
        else:
            logger.info("No config file found, using defaults")
            self._config = copy.deepcopy(DEFAULT_CONFIG)
            self.save()  # Create the default config file
        return self._config

    def _adopt_old_profiles(self):
        """
        Up to 1.2 a profile changed only on Save, so the settings in use may
        differ from the active one. Give them a name of their own: the saved
        profile would otherwise be overwritten at the next switch.
        """
        profiles, name = self._config['profiles'], self._config['active_profile']
        if name not in profiles:
            return
        number = 1
        while name in profiles:
            name = "default" if number == 1 else f"default {number}"
            number += 1
        self._config['active_profile'] = name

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
