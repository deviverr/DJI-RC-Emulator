"""
Keyboard, mouse and media keys: their names, and pressing them for the user.

  Windows : SendInput with scan codes, which games read too
  macOS   : CGEvent, with the permission that the virtual gamepad needs anyway
  other   : not available

A key is a place on the keyboard, named as on a US one. Games look at the place,
and with a Cyrillic layout switched on "W" would not exist otherwise.
"""
import ctypes
import ctypes.util
import sys

AVAILABLE = sys.platform in ('win32', 'darwin')

# name: (Windows scan code, 0x100 = extended; macOS key code or None)
KEYS = {
    'Ctrl': (0x1D, 59), 'Alt': (0x38, 58), 'Shift': (0x2A, 56), 'Cmd': (0x15B, 55),
    'Space': (0x39, 49), 'Enter': (0x1C, 36), 'Esc': (0x01, 53), 'Tab': (0x0F, 48),
    'Backspace': (0x0E, 51), 'Caps Lock': (0x3A, 57),
    'Up': (0x148, 126), 'Down': (0x150, 125), 'Left': (0x14B, 123), 'Right': (0x14D, 124),
    'Home': (0x147, 115), 'End': (0x14F, 119), 'Page Up': (0x149, 116), 'Page Down': (0x151, 121),
    'Insert': (0x152, 114), 'Delete': (0x153, 117),
    'Print Screen': (0x137, None), 'Scroll Lock': (0x46, None), 'Menu': (0x15D, None),
    'Num .': (0x53, 65), 'Num *': (0x37, 67), 'Num Plus': (0x4E, 69), 'Num /': (0x135, 75),
    'Num Enter': (0x11C, 76), 'Num -': (0x4A, 78),
}
for _names, _scan, _mac in (
        ('1234567890-=', 0x02, (18, 19, 20, 21, 23, 22, 26, 28, 25, 29, 27, 24)),
        ('QWERTYUIOP[]', 0x10, (12, 13, 14, 15, 17, 16, 32, 34, 31, 35, 33, 30)),
        ("ASDFGHJKL;'`", 0x1E, (0, 1, 2, 3, 5, 4, 38, 40, 37, 41, 39, 50)),
        ('\\ZXCVBNM,./', 0x2B, (42, 6, 7, 8, 9, 11, 45, 46, 43, 47, 44))):
    KEYS.update({name: (_scan + i, _mac[i]) for i, name in enumerate(_names)})
for _i, _mac in enumerate((122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111,
                           105, 107, 113, 106, 64, 79, 80, 90, None, None, None, None)):
    KEYS[f'F{_i + 1}'] = ((0x3B + _i if _i < 10 else 0x57 + _i - 10 if _i < 12 else
                           0x64 + _i - 12 if _i < 23 else 0x76), _mac)
for _i, (_scan, _mac) in enumerate(((0x52, 82), (0x4F, 83), (0x50, 84), (0x51, 85), (0x4B, 86),
                                    (0x4C, 87), (0x4D, 88), (0x47, 89), (0x48, 91), (0x49, 92))):
    KEYS[f'Num {_i}'] = (_scan, _mac)

MODIFIERS = ('Ctrl', 'Alt', 'Shift', 'Cmd')
MOUSE_BUTTONS = ('left', 'right', 'middle', 'back', 'forward')
# name: (Windows virtual key, macOS NX_KEYTYPE)
MEDIA = {'volume_up': (0xAF, 0), 'volume_down': (0xAE, 1), 'mute': (0xAD, 7),
         'play': (0xB3, 16), 'next': (0xB0, 17), 'previous': (0xB1, 18)}


def key_name(code: int) -> str | None:
    """The key with this scan code (Windows) or key code (macOS)."""
    column = 1 if sys.platform == 'darwin' else 0
    return next((name for name, codes in KEYS.items() if codes[column] == code), None)


def split_keys(text: str) -> list[str]:
    """'Ctrl+F5' as ['Ctrl', 'F5']; empty if this computer lacks one of them."""
    names = text.split('+')
    column = 1 if sys.platform == 'darwin' else 0
    return names if all(name in KEYS and KEYS[name][column] is not None for name in names) else []


class _WindowsSender:
    def __init__(self):
        from ctypes import wintypes

        class Mouse(ctypes.Structure):
            _fields_ = [('dx', wintypes.LONG), ('dy', wintypes.LONG), ('data', wintypes.DWORD),
                        ('flags', wintypes.DWORD), ('time', wintypes.DWORD), ('extra', ctypes.c_size_t)]

        class Key(ctypes.Structure):
            _fields_ = [('vk', wintypes.WORD), ('scan', wintypes.WORD), ('flags', wintypes.DWORD),
                        ('time', wintypes.DWORD), ('extra', ctypes.c_size_t)]

        class Either(ctypes.Union):
            _fields_ = [('mouse', Mouse), ('key', Key)]

        class Input(ctypes.Structure):
            _fields_ = [('type', wintypes.DWORD), ('either', Either)]
        self._mouse, self._key, self._either, self._input = Mouse, Key, Either, Input
        self._send_input = ctypes.WinDLL('user32', use_last_error=True).SendInput
        self._send_input.argtypes = [wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int]

    def _send(self, kind: int, **event):
        item = self._input(kind, self._either(**event))
        if not self._send_input(1, ctypes.byref(item), ctypes.sizeof(item)):
            raise OSError(ctypes.get_last_error(), "Windows refused the key press")

    def key(self, name: str, down: bool):
        scan = KEYS[name][0]
        self._send(1, key=self._key(0, scan & 0xFF, 8 | (scan >> 8) | (0 if down else 2), 0, 0))

    def button(self, name: str, down: bool):
        flag, data = {'left': (2, 0), 'right': (8, 0), 'middle': (0x20, 0),
                      'back': (0x80, 1), 'forward': (0x80, 2)}[name]
        self._send(0, mouse=self._mouse(0, 0, data, flag if down else flag * 2, 0, 0))

    def wheel(self, steps: int):
        self._send(0, mouse=self._mouse(0, 0, steps * 120 & 0xFFFFFFFF, 0x800, 0, 0))

    def move(self, dx: int, dy: int):
        self._send(0, mouse=self._mouse(dx, dy, 0, 1, 0, 0))

    def media(self, name: str):
        for up in (0, 2):
            self._send(1, key=self._key(MEDIA[name][0], 0, 1 | up, 0, 0))


class _Point(ctypes.Structure):
    _fields_ = [('x', ctypes.c_double), ('y', ctypes.c_double)]


class _MacSender:
    _FLAGS = {'Shift': 0x20000, 'Ctrl': 0x40000, 'Alt': 0x80000, 'Cmd': 0x100000}
    # button: (number, pressed, released, moved while pressed)
    _BUTTONS = {'left': (0, 1, 2, 6), 'right': (1, 3, 4, 7), 'middle': (2, 25, 26, 27),
                'back': (3, 25, 26, 27), 'forward': (4, 25, 26, 27)}

    def __init__(self):
        self._lib = lib = ctypes.CDLL(ctypes.util.find_library("ApplicationServices"))
        pointer = ctypes.c_void_p
        for name, result, arguments in (
                ('CGEventSourceCreate', pointer, [ctypes.c_int32]),
                ('CGEventSourceSetLocalEventsSuppressionInterval', None, [pointer, ctypes.c_double]),
                ('CGEventCreate', pointer, [pointer]),
                ('CGEventGetLocation', _Point, [pointer]),
                ('CGEventGetFlags', ctypes.c_uint64, [pointer]),
                ('CGEventSetFlags', None, [pointer, ctypes.c_uint64]),
                ('CGEventSetIntegerValueField', None, [pointer, ctypes.c_uint32, ctypes.c_int64]),
                ('CGEventCreateKeyboardEvent', pointer, [pointer, ctypes.c_uint16, ctypes.c_bool]),
                ('CGEventCreateMouseEvent', pointer, [pointer, ctypes.c_uint32, _Point, ctypes.c_uint32]),
                ('CGEventCreateScrollWheelEvent2', pointer,
                 [pointer, ctypes.c_uint32, ctypes.c_uint32] + [ctypes.c_int32] * 3),
                ('CGEventPost', None, [ctypes.c_uint32, pointer]),
                ('CFRelease', None, [pointer])):
            function = getattr(lib, name)
            function.restype, function.argtypes = result, arguments
        self._source = lib.CGEventSourceCreate(1)       # the state of the real devices
        # The real keyboard and mouse go on working right after a key of ours
        lib.CGEventSourceSetLocalEventsSuppressionInterval(self._source, 0.0)
        self._held_modifiers: set[str] = set()
        self._held_buttons: list[str] = []

    def _post(self, event):
        if not event:
            raise OSError("macOS refused the key press")
        self._lib.CGEventPost(0, event)
        self._lib.CFRelease(event)

    def key(self, name: str, down: bool):
        if name in self._FLAGS:
            (self._held_modifiers.add if down else self._held_modifiers.discard)(name)
        event = self._lib.CGEventCreateKeyboardEvent(self._source, KEYS[name][1], down)
        if event:
            # Shortcuts are recognised by these flags, not by the keys held
            flags = self._lib.CGEventGetFlags(event)
            if name in self._FLAGS and not down:
                flags &= ~self._FLAGS[name]
            for held in self._held_modifiers:
                flags |= self._FLAGS[held]
            self._lib.CGEventSetFlags(event, flags)
        self._post(event)

    def _pointer(self) -> _Point:
        event = self._lib.CGEventCreate(None)
        try:
            return self._lib.CGEventGetLocation(event)
        finally:
            self._lib.CFRelease(event)

    def button(self, name: str, down: bool):
        number, pressed, released, _ = self._BUTTONS[name]
        if down and name not in self._held_buttons:
            self._held_buttons.append(name)
        elif not down and name in self._held_buttons:
            self._held_buttons.remove(name)
        event = self._lib.CGEventCreateMouseEvent(
            self._source, pressed if down else released, self._pointer(), number)
        if event:
            self._lib.CGEventSetIntegerValueField(event, 1, 1)      # a single click
        self._post(event)

    def wheel(self, steps: int):
        self._post(self._lib.CGEventCreateScrollWheelEvent2(self._source, 1, 1, steps * 3, 0, 0))

    def move(self, dx: int, dy: int):
        place = self._pointer()
        number, _, _, moved = self._BUTTONS[self._held_buttons[-1]] if self._held_buttons else (0, 0, 0, 5)
        event = self._lib.CGEventCreateMouseEvent(
            self._source, moved, _Point(place.x + dx, place.y + dy), number)
        if event:       # games that lock the pointer look at the distance only
            self._lib.CGEventSetIntegerValueField(event, 4, dx)
            self._lib.CGEventSetIntegerValueField(event, 5, dy)
        self._post(event)

    def media(self, name: str):
        """Media keys are not keys on macOS but system events, made by AppKit."""
        ctypes.CDLL(ctypes.util.find_library("AppKit"))
        objc = ctypes.CDLL(ctypes.util.find_library("objc"))
        pointer, number = ctypes.c_void_p, ctypes.c_long
        for function in (objc.objc_getClass, objc.sel_registerName, objc.objc_autoreleasePoolPush):
            function.restype = pointer
        objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]
        objc.objc_autoreleasePoolPop.argtypes = [pointer]
        make = ctypes.CFUNCTYPE(pointer, pointer, pointer, ctypes.c_ulong, _Point, ctypes.c_ulong,
                                ctypes.c_double, number, pointer, ctypes.c_short, number, number)(
            ("objc_msgSend", objc))
        read = ctypes.CFUNCTYPE(pointer, pointer, pointer)(("objc_msgSend", objc))
        pool = objc.objc_autoreleasePoolPush()
        try:
            for state in (0xA, 0xB):        # down, up
                event = make(
                    objc.objc_getClass(b"NSEvent"), objc.sel_registerName(
                        b"otherEventWithType:location:modifierFlags:timestamp:windowNumber:"
                        b"context:subtype:data1:data2:"),
                    14, _Point(0, 0), state << 8, 0.0, 0, None, 8, MEDIA[name][1] << 16 | state << 8, -1)
                event = event and read(event, objc.sel_registerName(b"CGEvent"))
                if not event:
                    raise OSError("macOS refused the media key")
                self._lib.CGEventPost(0, event)     # belongs to the NSEvent: not released here
        finally:
            objc.objc_autoreleasePoolPop(pool)


def create_sender():
    """What presses keys on this computer, or None."""
    return {'win32': _WindowsSender, 'darwin': _MacSender}[sys.platform]() if AVAILABLE else None
