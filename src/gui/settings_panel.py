"""
Every setting of the app, beside the drawing of the controller.

A page is built from the config when it opens. A change goes into the panel's
copy of the config at once and reaches the app a moment later, so dragging a
slider does not write the file for every step.
"""
import copy
import sys

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QHBoxLayout, QLineEdit, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from src import assignments, controllers, keys, pads
from src.assignments import action_name
from src.config_manager import DEFAULT_CONFIG, PROFILE_KEYS, with_profile, without_profile
from src.gamepad import XBOX_BUTTONS
from src.gui.controls import (
    Choice, Curve, GroupedChoice, SliderRow, Switch, field, label, shortened,
)
from src.gui.key_dialog import KeyDialog
from src.gui.theme import THEMES
from src.input_processor import STICK_DIRECTIONS, TRIGGER_SOURCE_AXES

AXIS_NAMES = {
    'left_v': "Left stick, up and down", 'left_h': "Left stick, left and right",
    'right_v': "Right stick, up and down", 'right_h': "Right stick, left and right",
    'camera': "Left dial", 'scroll': "Right dial",
}
GAMEPAD_AXES = {
    'gamepad_left_y': "Gamepad left stick, up and down", 'gamepad_left_x': "Gamepad left stick, left and right",
    'gamepad_right_y': "Gamepad right stick, up and down", 'gamepad_right_x': "Gamepad right stick, left and right",
}
# Which stick flies what, as (left x, left y, right x, right y)
MODES = {
    1: ('left_h', 'right_v', 'right_h', 'left_v'), 2: ('left_h', 'left_v', 'right_h', 'right_v'),
    3: ('right_h', 'left_v', 'left_h', 'right_v'), 4: ('right_h', 'right_v', 'left_h', 'left_v'),
}
BUTTON_GROUPS = (
    ("Dials", {'camera_up': "Left dial, up", 'camera_down': "Left dial, down",
               'scroll_up': "Right dial, up", 'scroll_down': "Right dial, down"}),
    ("Shoulder buttons", {'video': "Video button", 'photo': "Photo button"}),
    ("5-way stick", {'hat_up': "5-way stick, up", 'hat_down': "5-way stick, down",
                     'hat_left': "5-way stick, left", 'hat_right': "5-way stick, right",
                     'stick_press': "5-way stick, pressed"}),
    ("Small buttons beside the sticks", {'side_arrow': "Arrow button", 'side_round': "Round button"}),
)
BUTTON_NAMES = {key: name for _, group in BUTTON_GROUPS for key, name in group.items()}
STICK_NAMES = {name: f"{name.partition('_')[0].capitalize()} stick, {name.rpartition('_')[2]}"
               for name in STICK_DIRECTIONS}
OTHER_KEY = 'key:?'         # opens the window that waits for a key
CONTROL_PAGES = {'left_stick': ('left_stick', None), 'right_stick': ('right_stick', None),
                 'left_dial': ('buttons', 'camera_up'), 'right_dial': ('buttons', 'scroll_up'),
                 'video': ('buttons', 'video'), 'photo': ('buttons', 'photo'),
                 'five_way': ('buttons', 'hat_up'), 'side_arrow': ('buttons', 'side_arrow'),
                 'side_round': ('buttons', 'side_round')}
PAGES = {
    'left_stick': ("Left stick", "Curve, rate, dead zone, keys"),
    'right_stick': ("Right stick", "Curve, rate, dead zone, keys"),
    'buttons': ("Buttons and dials", "Gamepad buttons, keys, mouse and more"),
    'gamepad': ("Gamepad", "What games see: Xbox or PlayStation"),
    'layout': ("Stick layout", "Modes 1 to 4 or your own"),
    'triggers': ("Triggers", "Sticks and dials as the triggers"),
    'connection': ("Connection", "Your controller, start and speed"),
    'profiles': ("Profiles", "A set of settings for every game"),
    'app': ("App", "Theme, log and help"),
}


def action_options(current: str, pad: str = 'xbox') -> list[tuple]:
    """Everything a control can do, for a GroupedChoice."""
    options = [("Nothing", "")]
    if keys.AVAILABLE:
        options.append(("Key or shortcut\u2026", OTHER_KEY))
    if current.startswith('key:'):
        options.append((action_name(current), current))
    options += [(f"{pads.PADS[pad].short} gamepad",),
                *((action_name(name, pad) + (", fully pressed" if name in ('LT', 'RT') else ""), name)
                  for name in (*XBOX_BUTTONS, 'LT', 'RT')
                  # macOS keeps this button of an Xbox controller for itself
                  if name != 'Guide' or pad != 'xbox' or sys.platform != 'darwin' or current == 'Guide')]
    for title, kind, names in (("Mouse", 'mouse', assignments.MOUSE), ("Sound and music", 'media', assignments.MEDIA),
                               ("This app", 'app', assignments.APP)):
        if keys.AVAILABLE or kind == 'app':
            options += [(title,), *((name, f"{kind}:{key}") for key, name in names.items())]
    return options


def _listed(names: list[str]) -> str:
    text = " and ".join(names) if len(names) < 3 else ", ".join(names)
    return text if len(text) < 36 else f"{len(names)} functions"


def control_labels(config: dict) -> dict[str, str]:
    """What each control does in games, for the drawing."""
    buttons, axes, kind = config['button_mapping'], config['axis_mapping'], pads.from_config(config)
    pad = pads.PADS[kind].short
    short = {'gamepad_left_x': "left X", 'gamepad_left_y': "left Y",
             'gamepad_right_x': "right X", 'gamepad_right_y': "right Y"}
    triggers = {config['trigger_mapping'].get('lt_axis'): action_name('LT', kind),
                config['trigger_mapping'].get('rt_axis'): action_name('RT', kind)}
    labels = {}
    for control, sources, axis in (('left_dial', ('camera_up', 'camera_down'), 'camera'),
                                   ('right_dial', ('scroll_up', 'scroll_down'), 'scroll'),
                                   ('video', ('video',), None), ('photo', ('photo',), None),
                                   ('side_arrow', ('side_arrow',), None), ('side_round', ('side_round',), None),
                                   ('five_way', controllers.FIVE_WAY, None)):
        names = [action_name(buttons.get(source) or "", kind) for source in sources]
        names += [triggers.get(axis) if axis else None,
                  *(f"{pad} {short[key]}" for key, source in axes.items() if axis and source == axis and key in short)]
        names = list(dict.fromkeys(name for name in names if name))
        if {'DPad Up', 'DPad Down', 'DPad Left', 'DPad Right'} <= set(names):
            names = ["DPad", *(name for name in names if not name.startswith('DPad'))]
        labels[control] = _listed(names) or "Not used"
    for control, side in (('left_stick', 'left'), ('right_stick', 'right')):
        driven = [key for key, source in axes.items() if source.startswith(side)]
        labels[control] = {
            frozenset(('gamepad_left_x', 'gamepad_left_y')): f"{pad} left stick",
            frozenset(('gamepad_right_x', 'gamepad_right_y')): f"{pad} right stick",
        }.get(frozenset(driven)) or f"{pad} " + ", ".join(short[key] for key in driven if key in short)
        pressed = [action_name(buttons[name], kind) for name in STICK_DIRECTIONS
                   if name.startswith(side) and buttons.get(name)]
        if pressed or not driven:
            labels[control] = _listed(([labels[control]] if driven else []) + pressed) or "Not used"
    return labels


class SettingsPanel(QWidget):
    """The side panel. Shows a list of pages, or one page."""

    settings_changed = Signal(dict)
    page_changed = Signal(str)          # name of the page, "" for the list
    guide_wanted = Signal()
    about_wanted = Signal()
    log_wanted = Signal()
    buttons_help_wanted = Signal()

    def __init__(self, config: dict, parent=None):
        super().__init__(parent)
        self.setObjectName("side")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedWidth(400)
        self.config = copy.deepcopy(config)
        self.page = ""
        self.fields: dict[str, QWidget] = {}    # the widgets of the open page
        self.seen: set[str] = set()             # buttons that arrived, expected or not
        self._pending: dict = {}
        self._axis = 'v'
        self._curve: Curve | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self.flush)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self._scroll)
        self.show_page("")

    def sources(self) -> set[str]:
        """The buttons and dials that the controller in use can send."""
        return controllers.button_sources(*controllers.from_config(self.config)) | self.seen

    # -- Changes --

    def set_config(self, config: dict):
        """Take over a config that was changed elsewhere."""
        self.flush()
        self.config = copy.deepcopy(config)
        self.show_page(self.page)

    def set_controller(self, found: dict):
        """Another controller is in use. Leaves alone what the user is typing."""
        self.seen.clear()
        self.config['last_controller'] = dict(found)
        if self.page in ('buttons', 'triggers'):
            self.show_page(self.page)
        elif self.page == 'connection':
            self.fields['controller_model'].setItemText(0, self._found_automatically())

    def add_seen(self, sources: set[str]) -> bool:
        """These buttons do arrive. False while the open page cannot change."""
        shown = self.page in ('buttons', 'triggers')
        if shown and (QApplication.activePopupWidget() or QApplication.mouseButtons()):
            return False                # the user is choosing something in it
        self.seen |= sources
        if shown:
            self.show_page(self.page)
        return True

    def flush(self):
        """Hand over what has been changed so far."""
        self._timer.stop()
        if self._pending:
            changes, self._pending = self._pending, {}
            self.settings_changed.emit(copy.deepcopy(changes))

    def _change(self, key: str, value, *path: str):
        """Set config[key], or config[key][path...], and pass it on soon."""
        if path:
            target = self.config.setdefault(key, {})
            for part in path[:-1]:
                target = target.setdefault(part, {})
            target[path[-1]] = value
        else:
            self.config[key] = value
        self._pending[key] = self.config[key]
        self._timer.start()

    def _replace(self, config: dict):
        """Switch to another whole set of settings now."""
        self._pending.update({key: config[key] for key in config if config[key] != self.config.get(key)})
        self.config = config
        self.flush()
        self.show_page(self.page)

    # -- Pages --

    def show_control(self, control: str):
        """Open the settings of a control in the drawing."""
        page, name = CONTROL_PAGES[control]
        self.show_page(page)
        chosen = self.fields.get(name)
        if chosen:
            chosen.setFocus(Qt.FocusReason.OtherFocusReason)
            self._scroll.widget().layout().activate()
            self._scroll.ensureWidgetVisible(chosen, 0, 90)

    def show_page(self, page: str):
        """Build a page; "" is the list of all pages."""
        changed, self.page = page != self.page, page
        position = 0 if changed else self._scroll.verticalScrollBar().value()
        self.fields, self._curve = {}, None
        content = QWidget()
        self._layout = QVBoxLayout(content)
        self._layout.setContentsMargins(26, 20, 26, 24)
        self._layout.setSpacing(4)
        if page:
            back = QPushButton("\u2039  All settings")
            back.setObjectName("link")
            back.clicked.connect(lambda: self.show_page(""))
            self._add(back)
        self._add(label(PAGES[page][0] if page else "Settings", "heading"))
        getattr(self, f"_build_{page or 'list'}")()
        self._layout.addStretch(1)
        old = self._scroll.takeWidget()
        if old:         # one of its widgets may still be handling a key press
            old.hide()
            old.deleteLater()
        self._scroll.setWidget(content)
        self._scroll.verticalScrollBar().setValue(position)
        if changed:
            self.page_changed.emit(page)

    def _add(self, widget: QWidget, space: int = 0):
        if space:
            self._layout.addSpacing(space)
        self._layout.addWidget(widget)
        return widget

    def _note(self, text: str, space: int = 2):
        self._add(label(text, "soft"), space)

    def _section(self, text: str):
        self._add(label(text, "section"), 18)

    def _button(self, text: str, on_click) -> QPushButton:
        button = QPushButton(text)
        button.clicked.connect(on_click)
        return button

    def _segments(self, options: dict, current, on_choice) -> QWidget:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        group = QButtonGroup(box)
        for value, text in options.items():
            button = QPushButton(text)
            button.setObjectName("segment")
            button.setCheckable(True)
            button.setChecked(value == current)
            button.clicked.connect(lambda _=False, v=value: on_choice(v))
            group.addButton(button)
            row.addWidget(button, stretch=1)
            self.fields[f"segment_{value}"] = button
        return box

    def _choice(self, name: str, title: str, options, current, on_choice, stacked=False, kind=Choice):
        choice = kind(options)
        # A long name must not make the page wider than the panel
        choice.setSizeAdjustPolicy(Choice.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        choice.setCurrentIndex(max(0, choice.findData(current)))
        choice.currentIndexChanged.connect(lambda _: on_choice(choice.currentData()))
        self.fields[name] = choice
        self._add(field(title, choice, stacked))

    def _build_list(self):
        self._note("Click a control on the left or choose here.")
        self._layout.addSpacing(10)
        for page, (title, detail) in PAGES.items():
            row = QPushButton(title)
            row.setObjectName("row")
            row.setToolTip(detail)
            row.setAccessibleDescription(detail)
            row.setMinimumHeight(60)
            inner = QVBoxLayout(row)
            inner.setContentsMargins(2, 0, 0, 7)
            text = label(detail, "soft", wrap=False)
            text.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            inner.addWidget(text, alignment=Qt.AlignmentFlag.AlignBottom)
            row.clicked.connect(lambda _=False, p=page: self.show_page(p))
            self.fields[f"page_{page}"] = self._add(row)

    def _build_left_stick(self):
        self._build_stick('left')

    def _build_right_stick(self):
        self._build_stick('right')

    def _build_stick(self, side: str):
        self._note("Drives: " + control_labels(self.config)[f"{side}_stick"])
        self._layout.addSpacing(8)

        def choose(axis):
            self._axis = axis
            self.show_page(self.page)
        self._add(self._segments({'v': "Up and down", 'h': "Left and right"}, self._axis, choose))
        axis = f"{side}_{self._axis}"
        settings = self.config['axes'][axis]
        self._curve = self._add(Curve(), 10)
        self._curve.set_settings(settings)

        def change(key, value):
            self._change('axes', value, axis, key)
            self._curve.set_settings(self.config['axes'][axis])
        for key, name, low, high, tip in (
                ('expo', "Expo", 0, 1, "Softer around the middle, stronger at the end"),
                ('rate', "Rate", 0.1, 1, "How far the game sees the stick go at full travel"),
                ('deadzone', "Dead zone", 0, 0.3, "Travel around the middle that is ignored")):
            row = SliderRow(name, low, high, 0.01, settings.get(key, 0), tip=tip)
            row.value_changed.connect(lambda value, k=key: change(k, value))
            self.fields[key] = self._add(row)
        smooth = SliderRow("Smoothing", 0, 0.99, 0.01, self.config['smoothing'].get(axis, 0),
                           tip="Evens out shaking, but adds delay")
        smooth.value_changed.connect(lambda value: self._change('smoothing', value, axis))
        self.fields['smoothing'] = self._add(smooth)
        invert = Switch("Invert", settings.get('inverted', False))
        invert.toggled.connect(lambda on: change('inverted', on))
        self.fields['inverted'] = self._add(invert)
        self._section("When pushed")
        self._note("The stick can press something in every direction, besides moving the gamepad's stick. "
                   "Stick layout turns that off.")
        self._layout.addSpacing(4)
        for name in STICK_DIRECTIONS:
            if name.startswith(side):
                self._assignment(name, STICK_NAMES[name].partition(", ")[2].capitalize(), STICK_NAMES[name])
        self._add_threshold('stick_button_threshold', "Push needed", "How far the stick has to go before it presses")

    def _assignment(self, source: str, title: str, full_name: str):
        """The choice of what a button, a dial or a stick direction does."""
        current = self.config['button_mapping'].get(source) or ""

        def choose(action):
            if action != OTHER_KEY:
                self._change('button_mapping', action, source)
            else:                       # not from inside the signal of a list still open
                QTimer.singleShot(0, self, lambda: self._ask_for_key(source, full_name))
        self._choice(source, title, action_options(current, pads.from_config(self.config)), current, choose, kind=GroupedChoice)

    def _ask_for_key(self, source: str, name: str):
        dialog = KeyDialog(name, self.window())
        dialog.exec()
        dialog.deleteLater()
        if dialog.action:
            self._change('button_mapping', dialog.action, source)
        self.show_page(self.page)       # with the new key in the list, or the old choice again

    def _add_threshold(self, key: str, name: str, tip: str):
        row = SliderRow(name, 0.1, 1, 0.01, self.config[key], tip=tip)
        row.value_changed.connect(lambda value: self._change(key, value))
        self.fields[key] = self._add(row)

    def _build_buttons(self):
        self._note("Choose what each one does." + (
            " Keys and mouse clicks go to the window in front, so not to this app." if keys.AVAILABLE else ""))
        sources, (kind, transport) = self.sources(), controllers.from_config(self.config)
        for title, group in BUTTON_GROUPS:
            group = {source: name for source, name in group.items() if source in sources}
            if not group:
                continue
            self._section(title)
            for source, name in group.items():
                self._assignment(source, name, name)
            if title == "Dials":
                self._add_threshold('camera_button_threshold', "Turn needed",
                                    "How far a dial has to turn before it presses")
        if sources - {*controllers.LEFT_DIAL, *controllers.RIGHT_DIAL}:
            return
        if not controllers.has_buttons(kind):
            self._note("This controller sends its sticks and dials to the computer, but no buttons."
                       if 'scroll_up' in sources else
                       "This controller sends its sticks and its dial to the computer, but no buttons.", 18)
        else:
            self._note("The buttons of this controller reach the computer only with USB debugging.", 18)
            self.fields['buttons_help'] = self._button("Show how", self.buttons_help_wanted.emit)
            self._add(self.fields['buttons_help'], 6)

    def _build_gamepad(self):
        self._note("What games take this controller for. Every profile has its own.")
        self._layout.addSpacing(8)

        def choose(kind):
            self._change('gamepad_type', kind)
            self.show_page(self.page)
        kind = pads.from_config(self.config)
        self._add(self._segments({name: pads.PADS[name].short for name in pads.available()}, kind, choose))
        self._note("Works in most games. The sticks are the most precise." if kind == 'xbox' else
                   "For games that show PlayStation buttons. Its sticks know 256 positions "
                   "from end to end, those of the Xbox controller 65,536.", 12)
        self._note("A running game may have to be started again after a change.", 8)

    def _build_layout(self):
        self._note("Which stick moves which stick of the gamepad. Mode 2 is the usual one.")
        self._layout.addSpacing(8)
        order = ('gamepad_left_x', 'gamepad_left_y', 'gamepad_right_x', 'gamepad_right_y')
        mapping = self.config['axis_mapping']
        current = {sources: mode for mode, sources in MODES.items()}.get(
            tuple(mapping.get(key) for key in order))

        def set_mode(mode):
            self._change('axis_mapping', dict(zip(order, MODES[mode])))
            self.show_page(self.page)
        self._add(self._segments({mode: f"Mode {mode}" for mode in MODES}, current, set_mode))

        def set_axis(key, value):
            self._change('axis_mapping', value, key)
            QTimer.singleShot(0, self, lambda: self.page == 'layout' and self.show_page('layout'))
        self._section("Your own layout")
        self._note("For each stick of the gamepad, the stick or dial of your controller that moves it.")
        self._layout.addSpacing(6)
        options = [("Nothing", ""), *((AXIS_NAMES[axis], axis)
                                      for axis in ('left_v', 'left_h', 'right_v', 'right_h', 'camera', 'scroll')
                                      if axis != 'scroll' or axis in mapping.values()
                                      or 'scroll_up' in self.sources())]
        for key, name in GAMEPAD_AXES.items():
            self._choice(key, name, options, mapping.get(key), lambda value, k=key: set_axis(k, value), stacked=True)

    def _build_triggers(self):
        self._note("A trigger follows one half of a stick or dial: up, right, or the dial "
                   "turned up. The middle is not pressed, the end is fully pressed.")
        self._layout.addSpacing(8)
        in_use = self.config['trigger_mapping'].values()
        options = [("Nothing", ""), *((AXIS_NAMES[axis], axis) for axis in TRIGGER_SOURCE_AXES
                                      if axis != 'scroll' or axis in in_use or 'scroll_up' in self.sources())]
        kind = pads.from_config(self.config)
        for key, name in (('lt_axis', f"Left trigger ({action_name('LT', kind)})"),
                          ('rt_axis', f"Right trigger ({action_name('RT', kind)})")):
            self._choice(key, name, options, self.config['trigger_mapping'].get(key) or "",
                         lambda value, k=key: self._change('trigger_mapping', value or None, k), stacked=True)

    def _build_connection(self):
        self._layout.addSpacing(8)
        self._choice('controller_model', "Controller",
                     [(self._found_automatically(), "auto"),
                      *((name, kind) for kind, name in controllers.NAMES.items() if kind != 'other')],
                     self.config['controller_model'],
                     lambda value: self._change('controller_model', value), stacked=True)
        auto = Switch("Connect when the app starts", self.config['auto_connect'])
        auto.toggled.connect(lambda on: self._change('auto_connect', on))
        self.fields['auto_connect'] = self._add(auto, 8)
        retry = SliderRow("Try again after", 0.5, 30, 0.5, self.config['reconnect_interval_s'], "{:.1f} s")
        retry.value_changed.connect(lambda value: self._change('reconnect_interval_s', value))
        self.fields['reconnect_interval_s'] = self._add(retry)
        poll = SliderRow("Read every", 1, 100, 1, self.config['poll_interval_ms'], "{:.0f} ms",
                         tip="Lower is faster. Controllers read over ADB ignore this.")
        poll.value_changed.connect(lambda value: self._change('poll_interval_ms', int(value)))
        self.fields['poll_interval_ms'] = self._add(poll)
        self._choice('rc_model_override', "Data format",
                     [("Find automatically", ""), ("38 bytes (RC-N1, serial)", "38-byte"),
                      ("32 bytes (RM330, RC 2, USB)", "32-byte")],
                     self.config['rc_model_override'] or "",
                     lambda value: self._change('rc_model_override', value or None))
        self._section("Controllers the app does not know")
        self._note("Add the USB product ID, for example 0x1234. "
                   + "Device Manager or System Information shows it.")
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 6, 0, 2)
        entry = QLineEdit()
        entry.setPlaceholderText("0x1234")
        entry.setAccessibleName("USB product ID")
        entry.returnPressed.connect(self._add_product_id)
        row.addWidget(entry, stretch=1)
        row.addWidget(self._button("Add", self._add_product_id))
        self.fields['product_id'] = entry
        self._add(box)
        self.fields['product_id_error'] = self._add(label("", "error"))
        self.fields['product_id_error'].hide()
        for number in self.config['custom_usb_pids']:
            text = number if isinstance(number, str) else f"0x{number:04X}"
            self._add(field(text, self._button(
                "Remove", lambda _=False, n=number: self._remove_product_id(n))))

    def _found_automatically(self) -> str:
        last = controllers.NAMES.get(self.config['last_controller'].get('kind'), "DJI RC")
        return f"Find automatically ({last})"

    def _add_product_id(self):
        text = self.fields['product_id'].text().strip()
        try:
            number = int(text, 16)      # computers show this number without 0x
            if not 0 < number <= 0xFFFF:
                raise ValueError
        except ValueError:
            self.fields['product_id_error'].setText("Use a number such as 0x1234.")
            self.fields['product_id_error'].show()
            return
        known = self.config['custom_usb_pids']
        if number not in known and f"0x{number:04X}" not in known:
            self._change('custom_usb_pids', [*known, f"0x{number:04X}"])
        self.show_page(self.page)

    def _remove_product_id(self, number):
        self._change('custom_usb_pids', [n for n in self.config['custom_usb_pids'] if n != number])
        QTimer.singleShot(0, self, lambda: self.show_page(self.page))

    def _build_profiles(self):
        active = self.config['active_profile']
        self._note("Everything you change is kept in the profile in use. Profiles hold the sticks, "
                   "buttons, dials and triggers.")
        self._section("In use")
        names = sorted({*self.config['profiles'], active}, key=str.lower)
        self._choice('profile', "Profile", [(name, name) for name in names], active,
                     lambda name: QTimer.singleShot(0, self, lambda: self.switch_profile(name)))
        if len(names) > 1:
            self.fields['delete'] = self._button("", self._delete_profile)
            self.fields['delete'].setText(shortened(self.fields['delete'], f"Delete \u201c{active}\u201d", 230))
            self._add(self.fields['delete'], 6)
        self._section("New profile")
        self._note("Starts as a copy of the one in use.")
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 6, 0, 2)
        entry = QLineEdit()
        entry.setPlaceholderText("Name")
        entry.setAccessibleName("Name of the new profile")
        entry.setMaxLength(40)
        entry.returnPressed.connect(self._create_profile)
        row.addWidget(entry, stretch=1)
        row.addWidget(self._button("Create", self._create_profile))
        self.fields['new_profile'] = entry
        self._add(box)
        self.fields['profile_error'] = self._add(label("", "error"))
        self.fields['profile_error'].hide()

    def switch_profile(self, name: str):
        if name != self.config['active_profile']:
            self.flush()
            self._replace(with_profile(self.config, name))

    def _create_profile(self):
        name = self.fields['new_profile'].text().strip()
        problem = ("Give the profile a name." if not name else
                   "There is a profile with this name already."
                   if name in {*self.config['profiles'], self.config['active_profile']} else "")
        if problem:
            self.fields['profile_error'].setText(problem)
            self.fields['profile_error'].show()
        else:
            self.switch_profile(name)

    def _delete_profile(self):
        name = self.config['active_profile']
        if self._confirm(f"Delete the profile \u201c{name}\u201d?", "Its settings cannot be brought back.", "Delete"):
            self.flush()
            self._replace(without_profile(self.config, name))

    def _build_app(self):
        self._section("Theme")
        self._add(self._segments(THEMES, self.config['theme'], self._set_theme), 4)
        self._section("Log")
        detailed = Switch("Record more details", self.config['detailed_log'])
        detailed.toggled.connect(lambda on: self._change('detailed_log', on))
        self.fields['detailed_log'] = self._add(detailed)
        self._add(self._button("Show the log", self.log_wanted.emit))
        self._section("Help")
        self._add(self._button("Setup guide", self.guide_wanted.emit), 4)
        self._add(self._button("About", self.about_wanted.emit), 4)

    def _set_theme(self, name: str):
        self._change('theme', name)
        self.flush()

    # -- Reset --

    def reset_page(self):
        """Defaults for the open page, or for everything from the list."""
        if not self.page:
            if not self._confirm("Reset all settings?", "Your other profiles stay as they are.", "Reset"):
                return
            keep = {key: self.config[key] for key in ('profiles', 'active_profile', 'window', 'last_controller')
                    if key in self.config}
            self._replace({**copy.deepcopy(DEFAULT_CONFIG), **keep})
            return
        if self.page == 'profiles' and not self._confirm(
                f"Reset the profile \u201c{self.config['active_profile']}\u201d?",
                "Sticks, buttons, dials and triggers go back to the defaults.", "Reset"):
            return
        config, defaults = copy.deepcopy(self.config), copy.deepcopy(DEFAULT_CONFIG)
        if self.page.endswith('_stick'):
            for axis in (f"{self.page[:-6]}_{direction}" for direction in 'vh'):
                config['axes'][axis] = defaults['axes'][axis]
                config['smoothing'][axis] = defaults['smoothing'][axis]
            for name in STICK_DIRECTIONS:
                if name.startswith(self.page):
                    config['button_mapping'][name] = defaults['button_mapping'][name]
            config['stick_button_threshold'] = defaults['stick_button_threshold']
        if self.page == 'buttons':      # the sticks have pages of their own
            defaults['button_mapping'].update({name: config['button_mapping'].get(name, "")
                                               for name in STICK_DIRECTIONS})
        for key in {'buttons': ('button_mapping', 'camera_button_threshold'), 'layout': ('axis_mapping',), 'gamepad': ('gamepad_type',),
                    'triggers': ('trigger_mapping',), 'app': ('theme', 'detailed_log'),
                    'connection': ('auto_connect', 'reconnect_interval_s', 'poll_interval_ms',
                                   'rc_model_override', 'custom_usb_pids', 'controller_model'),
                    'profiles': PROFILE_KEYS}.get(self.page, ()):
            config[key] = defaults[key]
        self._replace(config)

    def reset_text(self) -> str:
        return {'': "Reset all", 'profiles': "Reset this profile", 'app': "Reset app settings"}.get(
            self.page) or f"Reset {PAGES[self.page][0].lower()}"

    def _confirm(self, question: str, detail: str, action: str) -> bool:
        box = QMessageBox(self.window())
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(question)
        box.setInformativeText(detail)
        yes = box.addButton(action, QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is yes

    # -- Live --

    def show_sample(self, data: dict):
        if self._curve is not None:
            side = self.page[:-6]
            self._curve.set_position(data.get('stick_input', {}).get(f"{side}_{self._axis}", 0.0))
