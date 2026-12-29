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

# What a controller with a screen sends over ADB. The RC Pro was measured button
# by button (see adb_transport). C1, C2, Fn and Pause never leave a controller.
_OVER_ADB = {
    'rc_pro': LEFT_DIAL + RIGHT_DIAL + SHOULDERS + FIVE_WAY + SIDE,
    'other': LEFT_DIAL + RIGHT_DIAL + SHOULDERS + FIVE_WAY + SIDE,
}


def identify(name: str) -> str | None:
    """The kind of controller a model, product or port name belongs to, if known."""
    text = re.sub(r'[^a-z0-9]', '', name.lower())
    for kind, pattern in (('rc_pro2', 'rcpro2'), ('rc_pro', 'rcpro|rm510'), ('rc_n', 'rcn[123]|rc231'),
                          ('rc', 'rm330'), ('rc2', 'djirc2|rc331'), ('rc', 'djirc$')):
        if re.search(pattern, text):
            return kind
    return None


def has_screen(kind: str) -> bool:
    """Whether it runs Android, so that ADB can read its buttons."""
    return kind != 'rc_n'


def button_sources(kind: str, transport: str) -> set[str]:
    """
    The buttons and dials that reach the computer.

    transport: adb | usb | serial | "" while no connection was made yet, which
    counts as the best one. Over USB and serial only the dials arrive: with a
    button held, no register of the DJI RC changes.
    """
    if not has_screen(kind):
        return set(LEFT_DIAL)
    if transport in ('usb', 'serial'):
        return set(LEFT_DIAL + RIGHT_DIAL)
    return set(_OVER_ADB.get(kind, LEFT_DIAL + RIGHT_DIAL + SHOULDERS))


def from_config(config: dict) -> tuple[str, str]:
    """(kind, transport): the user's choice or the controller seen last."""
    last = config['last_controller']
    kind = config['controller_model']
    if kind not in NAMES:
        kind = last.get('kind')
    return (kind if kind in NAMES else 'rc'), last.get('transport', '')
