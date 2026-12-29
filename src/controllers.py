"""
The controllers the app knows: how to tell them apart, and which of their
controls reach the computer over which connection.
"""
import re

NAMES = {
    'rc': "DJI RC", 'rc2': "DJI RC 2", 'rc_pro': "DJI RC Pro", 'rc_pro2': "DJI RC Pro 2",
    'rc_n': "DJI RC-N1, N2 or N3", 'other': "Another controller",
}

LEFT_DIAL = ('camera_up', 'camera_down')
RIGHT_DIAL = ('scroll_up', 'scroll_down')
SHOULDERS = ('video', 'photo')
FIVE_WAY = ('hat_up', 'hat_down', 'hat_left', 'hat_right', 'stick_press')
SIDE = ('side_arrow', 'side_round')

# The controllers whose buttons were seen to arrive, and only over ADB. The RC Pro
# was measured button by button (see adb_transport). The DJI RC sends none, not
# even photo and video, and nobody has measured the others.
_OVER_ADB = {'rc_pro': SHOULDERS + FIVE_WAY + SIDE}


def identify(name: str) -> str | None:
    """The kind of controller a model, product or port name belongs to, if known."""
    text = re.sub(r'[^a-z0-9]', '', name.lower())
    for kind, pattern in (('rc_pro2', 'rcpro2'), ('rc_pro', 'rcpro|rm510'), ('rc_n', 'rcn[123]|rc231'),
                          ('rc', 'rm330'), ('rc2', 'djirc2|rc331'), ('rc', 'djirc$')):
        if re.search(pattern, text):
            return kind
    return None


def has_buttons(kind: str) -> bool:
    """Whether any of its buttons can be read, given the right connection."""
    return kind in _OVER_ADB


def button_sources(kind: str, transport: str) -> set[str]:
    """
    The buttons and dials that reach the computer.

    transport: adb | usb | serial | "" while no connection was made yet, which
    counts as the best one. Over USB and serial only the dials arrive: with a
    button held, no register of the DJI RC changes.
    """
    dials = LEFT_DIAL if kind == 'rc_n' else LEFT_DIAL + RIGHT_DIAL
    return {*dials, *(() if transport in ('usb', 'serial') else _OVER_ADB.get(kind, ()))}


def from_config(config: dict) -> tuple[str, str]:
    """(kind, transport): the user's choice or the controller seen last."""
    last = config['last_controller']
    kind = config['controller_model']
    if kind not in NAMES:
        kind = last.get('kind')
    return (kind if kind in NAMES else 'rc'), last.get('transport', '')
