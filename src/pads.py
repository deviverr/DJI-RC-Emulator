"""The gamepads the app can pretend to be, and what their buttons are called."""
import sys
from dataclasses import dataclass, field

_PLAYSTATION = {'A': "Cross", 'B': "Circle", 'X': "Square", 'Y': "Triangle", 'LB': "L1", 'RB': "R1",
                'LT': "L2", 'RT': "R2", 'LS': "L3", 'RS': "R3", 'Start': "Options", 'Guide': "PS button"}


@dataclass(frozen=True)
class Pad:
    title: str                  # "Games see " + title
    short: str
    buttons: dict = field(default_factory=dict)     # other names than on an Xbox controller


PADS = {
    'xbox': Pad("an Xbox controller", "Xbox"),
    'ds4': Pad("a DualShock 4", "DualShock 4", _PLAYSTATION | {'Back': "Share"}),
    'ds5': Pad("a DualSense", "DualSense", _PLAYSTATION | {'Back': "Create"}),
}


def available() -> list[str]:
    """The ones this computer can make. ViGEm on Windows has no DualSense."""
    return [kind for kind in PADS if kind != 'ds5' or sys.platform == 'darwin']


def from_config(config: dict) -> str:
    kind = config.get('gamepad_type')
    return kind if kind in available() else 'xbox'


def button_name(name: str, kind: str = 'xbox') -> str:
    return PADS[kind].buttons.get(name, name)
