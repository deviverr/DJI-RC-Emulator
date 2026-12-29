"""
What a control of the RC does: Xbox buttons, keys, the mouse, media, the app.

An assignment is a text in config['button_mapping']:
  ""                nothing
  "A", "LT"         an Xbox button or trigger, which gamepad.py presses
  "key:Ctrl+F5"     a key or shortcut, held as long as the control is
  "mouse:left"      a mouse button, the wheel or the pointer
  "media:mute"      a media key
  "app:pause"       a function of this app
"""
import logging
import sys
import threading
import time

from src import keys, pads

logger = logging.getLogger(__name__)

MOUSE = {
    'left': "Left click", 'right': "Right click", 'middle': "Middle click",
    'back': "Mouse back", 'forward': "Mouse forward",
    'wheel_up': "Wheel up", 'wheel_down': "Wheel down",
    'move_up': "Pointer up", 'move_down': "Pointer down",
    'move_left': "Pointer left", 'move_right': "Pointer right",
}
MEDIA = {'volume_up': "Volume up", 'volume_down': "Volume down", 'mute': "Mute",
         'play': "Play or pause", 'next': "Next track", 'previous': "Previous track"}
APP = {'next_profile': "Next profile", 'previous_profile': "Previous profile",
       'pause': "Pause control"}

_MOVES = {'mouse:move_up': (0, -1), 'mouse:move_down': (0, 1),
          'mouse:move_left': (-1, 0), 'mouse:move_right': (1, 0)}
_REPEATED = {'mouse:wheel_up', 'mouse:wheel_down', 'media:volume_up', 'media:volume_down'}
POINTER_SPEED = 1400        # pixels a second at full travel
POINTER_REST = 0.08         # travel around the middle that does not move the pointer
REPEAT_AFTER, REPEAT_EVERY = 0.35, 0.09     # seconds
TICK = 0.008


def action_name(action: str, pad: str = 'xbox') -> str:
    """The assignment as the user reads it; "" for nothing. pad: a key of pads.PADS."""
    kind, _, name = action.partition(':')
    if not name:
        return pads.button_name(action, pad)
    if kind == 'key':
        mac = sys.platform == 'darwin'
        shown = {'Cmd': "Cmd" if mac else "Win", 'Alt': "Option" if mac else "Alt",
                 'Num Plus': "Num +"}
        return " + ".join(shown.get(key, key) for key in name.split('+'))
    return {'mouse': MOUSE, 'media': MEDIA, 'app': APP}.get(kind, {}).get(name, action)


class Assignments:
    """
    Presses everything that is not an Xbox button.

    update() runs in the thread that reads the RC, load() in the window's. What
    goes on while a control is held (wheel, pointer) has a thread of its own, so
    its speed does not depend on how often the controller sends.
    """

    def __init__(self, on_app_action=None, sender=None):
        self.on_app_action = on_app_action      # called with a key of APP
        self._muted = False     # own window in front: keys would operate the app itself
        self._quiet = False     # muted or paused at the last sample
        self._sender = sender
        self._failed = False
        self._lock = threading.Lock()
        self._mapping: dict[str, str] = {}
        self._active: set[str] = set()          # controls that are pushed
        self._ignored: set[str] = set()         # pushed since before their assignment changed
        self._held: list[tuple[str, str]] = []  # ('key', 'W') or ('button', 'left')
        self._moves: dict[str, float] = {}
        self._repeats: dict[str, float] = {}    # action: when it is due again
        self._rest = [0.0, 0.0]
        self._work = threading.Event()
        self._thread: threading.Thread | None = None

    def load(self, mapping: dict):
        with self._lock:
            # A control that is still pushed must not press what it means only now
            self._ignored |= {source for source in self._active
                              if mapping.get(source) != self._mapping.get(source)}
            self._mapping = dict(mapping)
            if not self._quiet:
                self._press([self._mapping.get(source, "") for source in self._active - self._ignored])
            self._moves, self._repeats = {}, {}

    def mute(self, on: bool):
        """Press no keys for now."""
        self._muted = on
        if on:
            self.release()

    def release(self):
        """Let go at once, not only at the next sample."""
        with self._lock:
            self._quiet = True
            self._press([])
            self._moves, self._repeats = {}, {}

    def update(self, processed: dict, paused: bool = False) -> dict:
        """
        Take one sample; {} lets go of everything.

        Returns the sample for the gamepad, without the controls to be ignored.
        """
        with self._lock:
            active = {source for source in self._mapping if processed.get(source)}
            new, self._active = active - self._active, active
            self._ignored &= active
            live = {source: action for source, action in self._mapping.items()
                    if source in active - self._ignored}
            wanted = [action for source, action in live.items() if source in new and action.startswith('app:')]
            quiet = self._quiet = paused or self._muted
            self._press([] if quiet else list(live.values()))
            travel = processed.get('travel', {})
            self._moves = {} if quiet else {
                action: strength for source, action in self._mapping.items()
                if action in _MOVES and source not in self._ignored
                and (strength := travel.get(source, float(bool(processed.get(source))))) > POINTER_REST}
            fresh = [] if quiet else [live[source] for source in live if source in new]
            for action in fresh:
                self._tap(action)
            now = time.monotonic()
            self._repeats = {} if quiet else {
                action: now + REPEAT_AFTER if action in fresh else self._repeats.get(action, now + REPEAT_AFTER)
                for action in live.values() if action in _REPEATED}
            if self._moves or self._repeats:
                self._start_work()
            ignored = set(self._ignored)
        for action in wanted:
            if self.on_app_action:
                self.on_app_action(action[4:])
        return {**processed, **dict.fromkeys(ignored, False)} if ignored else processed

    # -- With the lock held --

    def _press(self, actions: list[str]):
        """Hold exactly these keys and mouse buttons."""
        wanted = []
        for action in actions:
            kind, _, name = action.partition(':')
            if kind == 'key':
                wanted += [('key', key) for key in keys.split_keys(name)]
            elif kind == 'mouse' and name in keys.MOUSE_BUTTONS:
                wanted.append(('button', name))
        wanted = list(dict.fromkeys(wanted))
        for item in reversed([item for item in self._held if item not in wanted]):
            if self._send(*item, False):        # or it stays pressed: the next sample tries again
                self._held.remove(item)
        for item in wanted:
            if item not in self._held and self._send(*item, True):
                self._held.append(item)

    def _tap(self, action: str):
        kind, _, name = action.partition(':')
        if action in ('mouse:wheel_up', 'mouse:wheel_down'):
            self._send('wheel', 1 if name == 'wheel_up' else -1)
        elif kind == 'media' and name in keys.MEDIA:
            self._send('media', name)

    def _send(self, what: str, *arguments) -> bool:
        """False if the system refused, as Windows does while it asks for a password."""
        try:
            if self._sender is None:
                self._sender = keys.create_sender()
            if self._sender is not None:
                getattr(self._sender, what)(*arguments)
            self._failed = False
            return True
        except Exception as e:
            if not self._failed:        # it would fail again for every sample
                logger.error("Could not press a key: %s", e)
            self._failed = True
            return False

    # -- While a control is held --

    def _start_work(self):
        self._work.set()
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True, name="HeldControls")
            self._thread.start()

    def _run(self):
        while True:
            self._work.wait()
            last = time.monotonic()
            while True:
                time.sleep(TICK)
                now = time.monotonic()
                with self._lock:
                    if not self._moves and not self._repeats:
                        self._work.clear()
                        self._rest = [0.0, 0.0]
                        break
                    self._step(now, min(now - last, 0.05))
                last = now

    def _step(self, now: float, passed: float):
        for action, strength in self._moves.items():
            reach = min(1.0, (strength - POINTER_REST) / (1 - POINTER_REST))
            for i, direction in enumerate(_MOVES[action]):
                self._rest[i] += direction * reach * reach * POINTER_SPEED * passed
        whole = [int(value) for value in self._rest]
        if any(whole):
            self._rest = [value - moved for value, moved in zip(self._rest, whole)]
            self._send('move', *whole)
        for action, due in self._repeats.items():
            if now >= due:
                self._repeats[action] = now + REPEAT_EVERY
                self._tap(action)
