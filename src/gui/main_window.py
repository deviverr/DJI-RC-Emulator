"""
Main window: the live drawing of the controller, the settings beside it and the log.

What is missing before a game can use the controller is written on the drawn
controller's screen, with a button that helps.
"""
import copy
import logging
import os
import sys
import threading

from PySide6.QtCore import QPoint, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QMainWindow, QMessageBox, QPushButton, QSizePolicy,
    QStackedWidget, QVBoxLayout, QWidget,
)

from src import controllers, pads
from src.adb_transport import UNAUTHORIZED_HELP, adb_install_hint, is_adb_available
from src.assignments import action_name
from src.config_manager import DEFAULT_CONFIG
from src.gui import controls, theme
from src.gui.controller_view import ControllerView
from src.gui.controls import Choice, MenuButton, label
from src.gui.log_view import LogView
from src.gui.settings_panel import (
    BUTTON_NAMES, CONTROL_PAGES, PAGES, STICK_NAMES, SettingsPanel, control_labels,
)
from src.rc_connection import scan_all_devices
from src.version import __app_name__, __author__, __description__, __kofi__, __version__, __website__

logger = logging.getLogger(__name__)

# Repaint rate for the drawing. The RC streams far faster than any display
# refreshes, so samples are coalesced down to this rate.
GUI_REFRESH_HZ = 60

VIGEM_URL = "https://github.com/nefarius/ViGEmBus/releases"
ACCESSIBILITY_URL = "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"


def app_folders() -> list[str]:
    """Where the files that ship with the app may be."""
    if getattr(sys, 'frozen', False):
        return [getattr(sys, '_MEIPASS', ''), os.path.dirname(sys.executable)]
    return [os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))]


class MainWindow(QMainWindow):
    """Main application window."""

    # Signals for thread-safe UI updates
    stick_data_received = Signal(dict)
    connection_changed = Signal(bool, str)
    controller_found = Signal(str, str)     # kind and transport, see controllers.py
    error_received = Signal(str)
    devices_scanned = Signal(list, bool)
    profile_step_wanted = Signal(int)       # +1 next, -1 previous
    paused_changed = Signal(bool)

    settings_changed = Signal(dict)
    guide_wanted = Signal()
    pause_wanted = Signal(bool)

    def __init__(self, config: dict | None = None):
        super().__init__()
        self.setWindowTitle(__app_name__)
        self.setMinimumSize(880, 520)
        self._config = copy.deepcopy(config or DEFAULT_CONFIG)
        self._is_connected = False
        self._connecting = self._wanted = False
        self._port = ""
        self._stats = ""
        self._error = ""
        self._gamepad = ('ready', "")
        self._paused = False
        self._problem: str | None = None    # None | 'adb_auth' | 'driver'
        self._scan_running = False
        self._scan_again = False
        self._pending_stick_data: dict | None = None

        # Callbacks set by the application
        self.on_connect_clicked = None
        self.on_disconnect_clicked = None

        # macOS shows the icon of the app itself
        for path in (os.path.join(folder, name) for folder in app_folders() if sys.platform != 'darwin'
                     for name in ("DJI_RC_Icon_12x12.png", "icon.ico")):
            if os.path.exists(path) and not QIcon(path).isNull():
                self.setWindowIcon(QIcon(path))
                break

        self._build_ui()
        self.set_theme(self._config['theme'])
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._system_theme_changed)

        self.stick_data_received.connect(self._queue_stick_data)
        self.connection_changed.connect(self._update_connection)
        self.controller_found.connect(self._set_controller)
        self.error_received.connect(self._show_error)
        self.devices_scanned.connect(self._on_devices_scanned)
        self.profile_step_wanted.connect(self._step_profile)
        self.paused_changed.connect(self._show_paused)

        self._render_timer = QTimer(self)
        self._render_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._render_timer.timeout.connect(self._render_pending_stick_data)
        self._render_timer.start(1000 // GUI_REFRESH_HZ)

        self._scan_timer = QTimer(self)
        self._scan_timer.timeout.connect(self._auto_refresh_ports)
        self._scan_timer.start(3000)
        self._refresh_ports()

    # -- Building --

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._view = ControllerView()
        self._view.control_clicked.connect(self._open_control)
        self._panel = SettingsPanel(self._config)
        self._panel.settings_changed.connect(self._settings_edited)
        self._panel.page_changed.connect(self._page_opened)
        self._panel.guide_wanted.connect(self.guide_wanted)
        self._panel.about_wanted.connect(self._show_about)
        self._panel.log_wanted.connect(self.open_log)
        self._panel.buttons_help_wanted.connect(self._show_buttons_help)
        self._log = LogView()
        self._log.detailed_changed.connect(self._set_detailed_log)

        main = QWidget()
        row = QHBoxLayout(main)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._view, stretch=1)
        row.addWidget(self._panel)
        self._panel.hide()
        self._stack = QStackedWidget()
        self._stack.addWidget(main)
        self._stack.addWidget(self._log)
        layout.addWidget(self._stack, stretch=1)

        bar = QWidget()
        bar.setObjectName("bar")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        bar.setFixedHeight(66)
        row = QHBoxLayout(bar)
        row.setContentsMargins(18, 0, 18, 0)
        row.setSpacing(10)

        self._back_btn = self._bar_button("Back", self.go_back)
        self._profile_btn = MenuButton()
        self._profile_btn.setToolTip("Every profile has its own settings")
        self._profile_menu = self._profile_btn.menu_to_open
        self._profile_menu.aboutToShow.connect(self._fill_profile_menu)
        self._port_combo = Choice([("Find controller automatically", None)])
        self._port_combo.setAccessibleName("Controller")
        self._port_combo.setObjectName("pill")
        self._port_combo.setMaximumWidth(290)
        self._port_combo.activated.connect(self._device_chosen)
        self._hint = label("", "soft", wrap=False)
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._scan_btn = self._bar_button("Check again", lambda: self._refresh_ports(probe_claim=True))
        self._log_btn = self._bar_button("Log", self.open_log)
        self._settings_btn = self._bar_button("Settings", self.open_settings)
        self._connect_btn = self._bar_button("Connect", self._on_connect)
        self._connect_btn.setObjectName("primary")
        self._disconnect_btn = self._bar_button("Disconnect", self._on_disconnect)
        self._reset_btn = self._bar_button("Reset", self._panel.reset_page)
        for widget in (self._back_btn, self._profile_btn, self._port_combo):
            row.addWidget(widget)
        row.addWidget(self._hint, stretch=1)
        for widget in (self._scan_btn, self._log_btn, self._settings_btn, self._connect_btn,
                       self._disconnect_btn, self._reset_btn):
            row.addWidget(widget)
        layout.addWidget(bar)

        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, self.go_back)
        for sequence, action in ((QKeySequence.StandardKey.Preferences, self.open_settings),
                                 (QKeySequence("Ctrl+L"), self.open_log)):
            QShortcut(QKeySequence(sequence), self, action)
        self._show_config()
        self._refresh()
        self._view.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._view.setFocus()       # no button starts out highlighted

    @staticmethod
    def _bar_button(text: str, on_click) -> QPushButton:
        button = QPushButton(text)
        button.clicked.connect(lambda: on_click())
        return button

    # -- Theme and config --

    def set_theme(self, name: str):
        palette = theme.palette_for(name)
        controls.set_palette(palette)
        QApplication.instance().setStyleSheet(theme.style_sheet(palette))
        self._view.set_palette(palette)

    def _system_theme_changed(self, *_):
        if self._config['theme'] == 'system':
            self.set_theme('system')

    def set_config(self, config: dict):
        """Show a config that the application has just applied."""
        changed_theme = config['theme'] != self._config['theme']
        self._config = copy.deepcopy(config)
        if changed_theme:
            self.set_theme(config['theme'])
        self._show_config()
        self._refresh()

    def _show_config(self):
        self._view.set_controller(controllers.from_config(self._config)[0], self._panel.sources())
        self._view.set_labels(control_labels(self._config))
        name = self._config['active_profile']
        self._profile_btn.setToolTip(name)
        self._profile_btn.setText(
            f"Profile: {name if len(name) <= 16 else name[:15].rstrip() + '\u2026'}".replace('&', '&&'))
        self._fill_profile_menu()
        self._log.detailed.setChecked(self._config['detailed_log'])

    @Slot(str, str)
    def _set_controller(self, kind: str, transport: str):
        """Show another controller, and remember it for the next start."""
        found = {'kind': kind, 'transport': transport}
        last = self._config['last_controller']
        if all(last.get(key) == value for key, value in found.items()):
            return
        self._panel.set_controller(found)
        self._config['last_controller'] = found
        self._show_config()
        self.settings_changed.emit({'last_controller': found})

    def _settings_edited(self, changes: dict):
        self.settings_changed.emit(changes)

    def _set_detailed_log(self, on: bool):
        self._panel.flush()
        self._panel.set_config({**self._panel.config, 'detailed_log': on})
        self.settings_changed.emit({'detailed_log': on})

    def _profiles(self) -> list[str]:
        return sorted({*self._config['profiles'], self._config['active_profile']}, key=str.lower)

    @Slot(int)
    def _step_profile(self, step: int):
        if QApplication.activeModalWidget():
            return                  # what is being chosen there belongs to this profile
        names = self._profiles()
        self._panel.switch_profile(names[(names.index(self._config['active_profile']) + step) % len(names)])

    @Slot(bool)
    def _show_paused(self, paused: bool):
        self._paused = paused
        self._refresh()

    def _fill_profile_menu(self):
        self._profile_menu.clear()
        active = self._config['active_profile']
        for name in self._profiles():
            action = QAction(name.replace('&', '&&'), self._profile_menu, checkable=True)
            action.setChecked(name == active)
            action.triggered.connect(lambda _=False, n=name: self._panel.switch_profile(n))
            self._profile_menu.addAction(action)
        self._profile_menu.addSeparator()
        self._profile_menu.addAction("New or delete\u2026", lambda: self.open_settings('profiles'))

    # -- Moving between the screens --

    @property
    def _in_settings(self) -> bool:
        return not self._panel.isHidden() and self._stack.currentIndex() == 0

    @property
    def _in_log(self) -> bool:
        return self._stack.currentIndex() == 1

    def open_settings(self, page: str = ""):
        self._stack.setCurrentIndex(0)
        if self._panel.isHidden():
            self._panel.show()
            self._view.set_settings_mode(True)
        self._panel.show_page(page)
        self._page_opened(page)

    def _open_control(self, control: str):
        self.open_settings(CONTROL_PAGES[control][0])
        self._panel.show_control(control)
        self._view.set_selected(control)
        self._refresh()

    def _page_opened(self, page: str):
        if not self._panel.isHidden():
            self._view.set_selected(page if page in ('left_stick', 'right_stick') else None)
            self._refresh()

    def open_log(self):
        self._stack.setCurrentIndex(1)
        self._refresh()

    def go_back(self):
        """One step back: log, settings page, list of settings, main screen."""
        if self._in_log:
            self._stack.setCurrentIndex(0)
        elif self._in_settings and self._panel.page:
            self._panel.show_page("")
            return
        elif self._in_settings:
            self._panel.flush()
            self._panel.hide()
            self._view.set_settings_mode(False)
        self._refresh()

    # -- What is shown --

    def _problems(self) -> list[tuple]:
        """Everything that is missing: (title, detail, button, callback)."""
        found = []
        state, detail = self._gamepad
        kind, _ = controllers.from_config(self._config)
        if self._problem == 'driver' and not self._is_connected:
            found.append(("Let this computer read the sticks",
                          "The controller needs one more setup step" if sys.platform == 'win32'
                          else "Another app is using the controller", "Show how", self._show_device_help))
        # The DJI RC gains nothing: its sticks are live over USB, and it has no
        # buttons to read either way
        elif self._problem == 'adb_auth' and not (self._is_connected and kind == 'rc'):
            found.append(("Let this computer read the controller" if not self._is_connected else
                          "Let this computer read the buttons" if controllers.has_buttons(kind) else
                          "Get faster sticks",
                          "Allow USB debugging on the controller's screen", "Show how",
                          self._show_device_help))
        if state == 'missing':
            found.append(("Install the virtual gamepad", "ViGEmBus is missing on this PC",
                          "Get it", self._install_vigem))
        elif state == 'permission':
            found.append(("Allow the virtual gamepad",
                          "Turn on DJI RC Emulator under Accessibility", "Open",
                          lambda: QDesktopServices.openUrl(QUrl(ACCESSIBILITY_URL))))
        elif state == 'unavailable':
            found.append(("The virtual gamepad did not start", detail or "The log says why",
                          "Show log", self.open_log))
        return found

    def _refresh(self):
        """Bring the texts and buttons in line with the state."""
        settings, log = self._in_settings, self._in_log
        home = not settings and not log
        connected = self._is_connected
        for widget, visible in (
                (self._back_btn, not home), (self._profile_btn, home or settings),
                (self._port_combo, home and not connected), 
                (self._scan_btn, home and (not connected or self._problem == 'adb_auth')),
                (self._log_btn, home), (self._settings_btn, home),
                (self._connect_btn, home and not connected and not self._connecting),
                (self._disconnect_btn, home and (connected or self._connecting)),
                (self._reset_btn, settings)):
            widget.setVisible(visible)
        self._disconnect_btn.setText("Disconnect" if connected else "Stop")
        page = self._panel.page
        self._reset_btn.setText(self._panel.reset_text())
        self._hint.setText("Changes apply at once" if settings else
                           "Click a control to change what it does" if home and connected else "")

        screen, problems = self._view.screen, self._problems()
        steps = {1: "One step", 2: "Two steps"}.get(len(problems), "Some steps")
        if settings and page in PAGES:
            stick = page.endswith('_stick')
            screen.show_message(PAGES[page][0], "Move it to see the curve respond" if stick else PAGES[page][1],
                                bars=connected and page in ('layout', 'triggers', 'buttons'))
        elif settings:
            screen.show_message("Settings", f"Profile: {self._config['active_profile']}")
        elif connected and self._paused:
            screen.show_message("Paused", "Games get nothing from the controller.", problems=(
                ("Give control back", "Use the same control again or click here", "Resume",
                 lambda: self.pause_wanted.emit(False)),))
        elif connected and self._gamepad[0] == 'ready':
            screen.show_message(
                "Ready to play", f"Games see {pads.PADS[pads.from_config(self._config)].title}", self._stats, bars=True,
                problems=tuple(problems))
        elif connected:
            screen.show_message(f"Connected. {steps} left", "Games cannot see the controller yet.",
                                problems=tuple(problems))
        elif self._problem:
            screen.show_message(f"Your controller is here. {steps} left",
                                "Games cannot see it yet.", problems=tuple(problems))
        elif self._connecting:
            screen.show_message("Looking for your controller",
                                "Turn it on and plug the USB-C cable into its bottom port.",
                                self._error, problems=tuple(problems))
        else:
            screen.show_message("Not connected", "Plug the controller in with USB-C and press Connect.",
                                self._error, problems=tuple(problems))

    # -- Called by the application --

    def set_gamepad_state(self, state: str, detail: str = ""):
        """state: ready | missing (driver) | permission (macOS) | unavailable."""
        self._gamepad = (state, detail)
        self._refresh()

    def set_connecting(self, connecting: bool):
        self._connecting = self._wanted = connecting
        self._error = ""
        self._refresh()

    def update_stats(self, pps: float, model: str, elapsed: float):
        """Show the connection in one line, once a second."""
        transport = self._port.partition(':')[0]
        seconds = int(elapsed)
        clock = f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}" if seconds >= 3600 \
            else f"{seconds // 60}:{seconds % 60:02d}"
        self._stats = " \u00b7 ".join(filter(None, (model, transport, f"{pps:.0f} packets/s", clock)))
        if self._is_connected and self._view.screen.bars.isVisibleTo(self) and not self._in_settings:
            self._view.screen.detail.setText(self._stats)
            self._view.screen.detail.setVisible(True)

    # -- Slots --

    @Slot(dict)
    def _queue_stick_data(self, data: dict):
        if self._is_connected:      # a late sample would move the sticks again
            self._pending_stick_data = data

    @Slot()
    def _render_pending_stick_data(self):
        data, self._pending_stick_data = self._pending_stick_data, None
        if data is not None and not self.isMinimized():
            self._show_sample(data)

    def _show_sample(self, data: dict):
        self._view.show_sample(data)
        self._panel.show_sample(data)
        unexpected = {source for source in BUTTON_NAMES if data.get(source)} - self._panel.sources()
        if unexpected and self._panel.add_seen(unexpected):
            self._show_config()     # it does arrive, so it can be set up
        mapping, kind = self._config['button_mapping'], pads.from_config(self._config)
        pressed = [f"{name}: {action_name(mapping.get(source) or '', kind) or 'nothing'}"
                   for source, name in (BUTTON_NAMES | STICK_NAMES).items()
                   if data.get(source) and (source in BUTTON_NAMES or mapping.get(source))]
        for key, name in (('left_trigger', action_name('LT', kind)), ('right_trigger', action_name('RT', kind))):
            if data.get(key):
                pressed.append(f"{name} {data[key] / 255:.0%}")
        line = self._view.screen.pressed
        text = line.fontMetrics().elidedText(" \u00b7 ".join(pressed), Qt.TextElideMode.ElideRight, line.width())
        if self._view.screen.pressed.text() != text:
            self._view.screen.pressed.setText(text)

    @Slot(bool, str)
    def _update_connection(self, connected: bool, port: str):
        # After a lost link the app keeps trying, until the user stops it
        self._connecting = self._wanted and not connected
        self._is_connected = connected
        self._port = port
        self._error = ""
        self._stats = ""
        self._view.set_live(connected)
        if connected and (self._problem == 'driver' or port.startswith('ADB:')):
            self._problem = None        # solved, and nobody looks again while connected
        if not connected:
            # Centre the display and drop a sample that was not drawn yet
            self._pending_stick_data = None
            self._show_sample({})
        self._refresh()

    @Slot(str)
    def _show_error(self, message: str):
        # Some messages are whole instructions. The screen has room for one line.
        self._error = message.strip().splitlines()[0] if message.strip() else ""
        self._view.screen.detail.setToolTip(message)
        if not self._is_connected:
            self._refresh()

    # -- Looking for devices --

    def _auto_refresh_ports(self):
        """
        Periodic device-list refresh.

        Skipped while connected (the device list is frozen anyway and a scan
        would fight the active transport) and while the dropdown is open, so
        the list does not change out from under the user mid-selection.
        """
        if self._is_connected or self._port_combo.view().isVisible():
            return
        self._refresh_ports(probe_claim=False)

    def _refresh_ports(self, probe_claim: bool = True):
        """
        Look for devices in the background and then update the dropdown.

        Not on the GUI thread: adb alone can take seconds to answer. A probing
        scan asked for while another scan runs is done right after it.
        """
        if self._scan_running:
            self._scan_again = self._scan_again or probe_claim
            return
        self._scan_running = True

        def scan():
            try:
                devices = scan_all_devices(probe_claim=probe_claim)
            except Exception:
                logger.exception("Device scan failed")
                devices = []
            try:
                self.devices_scanned.emit(devices, probe_claim)
            except RuntimeError:
                pass    # the window was closed meanwhile

        threading.Thread(target=scan, daemon=True, name="DeviceScan").start()

    @Slot(list, bool)
    def _on_devices_scanned(self, devices: list, probed: bool):
        self._scan_running = False
        if self._scan_again:
            self._scan_again = False
            self._refresh_ports(probe_claim=True)
        self._show_when_closed(devices, probed)

    def _show_when_closed(self, devices: list, probed: bool):
        """Never change the list under the cursor: wait for the popup to close."""
        if self._port_combo.view().isVisible():
            QTimer.singleShot(200, self, lambda: self._show_when_closed(devices, probed))
        elif probed or not self._is_connected:
            self._show_devices(devices)

    def _show_devices(self, devices: list):
        """Fill the dropdown and note what keeps a device from working."""
        current = self._port_combo.currentData()
        chosen = self._port_combo.currentText()
        self._port_combo.blockSignals(True)
        self._port_combo.clear()
        self._port_combo.addItem("Find controller automatically", None)
        needs_driver = needs_adb_auth = False
        for dev in devices:
            serial = f" S/N:{dev['serial_short']}" if dev.get('serial_short') else ""
            if dev['type'] == 'adb':
                needs_adb_auth = needs_adb_auth or bool(dev.get('needs_auth'))
                kind = "adb_unauthorized" if dev.get('needs_auth') else "adb"
                self._port_combo.addItem(f"{dev['description']}{serial}",
                                         {"type": kind, "serial": dev['serial']})
            elif dev['type'] == 'serial':
                self._port_combo.addItem(f"{dev['device']} \u2014 {dev['description']}",
                                         {"type": "serial", "port": dev['device']})
            elif dev['type'] == 'usb' and dev.get('needs_zadig'):
                needs_driver = True
                self._port_combo.addItem(f"{dev['description']} (USB, needs setup)",
                                         {"type": "usb_zadig", "pid": dev['pid']})
            elif dev['type'] == 'usb':
                self._port_combo.addItem(f"{dev['description']} (USB{serial})",
                                         {"type": "usb", "pid": dev['pid']})
        for i in range(self._port_combo.count()):
            if current and self._port_combo.itemData(i) == current:
                self._port_combo.setCurrentIndex(i)
                break
        gone = bool(current) and self._port_combo.currentData() != current
        if gone and self._is_connected:     # still in use, or lost in a moment
            self._port_combo.addItem(chosen, current)
            self._port_combo.setCurrentIndex(self._port_combo.count() - 1)
        self._port_combo.blockSignals(False)
        if gone and self._connecting:       # search for what the list says now
            self._on_connect()

        if not self._is_connected:
            found = [(controllers.identify(dev.get('model') or dev['description']), dev['type'])
                     for dev in devices if dev.get('is_dji') and not dev.get('needs_auth')]
            found = [(kind, transport) for kind, transport in found if kind]
            if found:
                self._set_controller(*found[0])

        # Authorising ADB matters even while connected: some controllers send
        # their buttons and real-time sticks only that way.
        problem = ('adb_auth' if needs_adb_auth else
                   'driver' if needs_driver and not self._is_connected else None)
        solved = self._problem == 'adb_auth' and any(dev['type'] == 'adb' for dev in devices)
        if problem != self._problem:
            self._problem = problem
            self._refresh()
            if solved and not problem and self._is_connected:
                self._on_disconnect()   # connect again, now with the buttons
                self._on_connect()

    # -- Help --

    def _message(self, title: str, text: str, detail: str, icon=QMessageBox.Icon.Information):
        box = QMessageBox(self)
        box.setIcon(icon)
        box.setWindowTitle(title)
        box.setText(text)
        box.setInformativeText(detail)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        box.exec()

    def _show_device_help(self):
        """Explain what the reported problem needs."""
        if self._problem == 'adb_auth':
            self._message("Allow USB debugging", "The controller has not authorised this computer.",
                          UNAUTHORIZED_HELP)
        elif sys.platform == 'win32':
            with_screen = (
                "The easy way, for a controller with a screen (DJI RC, RC 2, RC Pro):\n"
                + ("" if is_adb_available() else
                   f"\u2022 Install Google's platform tools. In a terminal: {adb_install_hint()}\n"
                   "\u2022 Restart this app\n")
                + "\u2022 On the controller: Settings \u2192 About, tap the build number until developer "
                "mode turns on, then turn on USB debugging\n"
                "\u2022 Plug the cable in again and tap Allow\n\n")
            self._message(
                "Set up the controller", "Windows does not let the app read the controller yet.",
                with_screen +
                "The other way, for every controller, is the WinUSB driver:\n"
                "\u2022 Get Zadig from https://zadig.akeo.ie and start it as administrator\n"
                "\u2022 Options \u2192 List All Devices\n"
                "\u2022 Choose \u201cBULK Interface (Interface 1)\u201d, not Interface 0 or 2\n"
                "\u2022 Choose WinUSB on the right and click Replace Driver\n"
                "\u2022 Plug the controller in again and click Check again")
        elif sys.platform == 'darwin':
            self._message(
                "The controller is busy", "Another app is using the controller.",
                "Try in this order:\n"
                "1. Quit DJI Assistant 2, DJI Virtual Flight and Android File Transfer\n"
                "2. Run in Terminal: adb kill-server\n"
                "3. Plug the USB-C cable into the bottom port of the controller again\n"
                "4. Accept the USB prompt on the controller, if there is one\n"
                "5. Click Check again")
        else:
            self._message(
                "USB permissions", "This user may not open the controller.",
                "Add a udev rule in /etc/udev/rules.d/99-dji.rules:\n\n"
                '  SUBSYSTEM=="usb", ATTR{idVendor}=="2ca3", MODE="0666"\n\n'
                "Then run:\n  sudo udevadm control --reload-rules && sudo udevadm trigger\n\n"
                "Plug the controller in again and click Check again.")

    def _show_buttons_help(self):
        """How a controller with a screen can send its buttons."""
        self._message(
            "Use the buttons", "The buttons need USB debugging on the controller.",
            ("" if is_adb_available() else
             f"\u2022 Install Google's platform tools. In a terminal: {adb_install_hint()}\n"
             "\u2022 Restart this app\n")
            + "\u2022 On the controller: Settings \u2192 About, tap the build number until developer mode "
            "turns on\n"
            "\u2022 Settings \u2192 Developer options: turn on USB debugging\n"
            "\u2022 Plug the cable in again and tap Allow on the controller's screen")

    def _install_vigem(self):
        """Start the bundled driver installer, or open its page."""
        for folder in app_folders():
            installer = os.path.join(folder, "ViGEmBus_Setup_x64.msi")
            if os.path.exists(installer):
                QDesktopServices.openUrl(QUrl.fromLocalFile(installer))
                break
        else:
            QDesktopServices.openUrl(QUrl(VIGEM_URL))
        self._message("Install ViGEmBus", "Restart the app when the driver is installed.",
                      f"ViGEmBus makes the gamepad that games see. Its page:\n{VIGEM_URL}")

    def _show_about(self):
        self._message(
            f"About {__app_name__}", f"{__app_name__} {__version__}",
            f"{__description__}\n\nAuthor: {__author__}\n{__website__}\nSupport: {__kofi__}\n\n"
            "Protocol based on DJI_RC-N1_SIMULATOR_FLY_DCL by Ivan Yakymenko.\n"
            + ("Virtual gamepad: ViGEm and vgamepad." if sys.platform == 'win32'
               else "Virtual gamepad: macOS CoreHID."))

    # -- Connecting --

    def _device_chosen(self):
        if self._connecting:    # the running search goes on with the new choice
            self._on_connect()

    def _on_connect(self):
        device_info = self._port_combo.currentData()  # None or dict
        if isinstance(device_info, dict) and device_info.get('type') in ('usb_zadig', 'adb_unauthorized'):
            self._problem = 'driver' if device_info['type'] == 'usb_zadig' else 'adb_auth'
            self._show_device_help()
        elif self.on_connect_clicked:
            self.on_connect_clicked(device_info)

    def _on_disconnect(self):
        self._wanted = False
        if self.on_disconnect_clicked:
            self.on_disconnect_clicked()
        self.set_connecting(False)

    # -- Window --

    def closeEvent(self, event):
        self._panel.flush()
        event.accept()

    def get_window_geometry(self) -> dict:
        # move() places the frame, resize() sets the size without it
        return {'x': self.x(), 'y': self.y(), 'width': self.width(), 'height': self.height()}

    def restore_window_geometry(self, config: dict):
        x, y = (None if config.get(key) is None else int(config[key]) for key in ('x', 'y'))
        # The screen it was on may be gone
        screen = QGuiApplication.screenAt(QPoint(x + 60, y + 10)) if None not in (x, y) else None
        room = (screen or QGuiApplication.primaryScreen()).availableGeometry()
        # Leave space for the title bar: the buttons are at the bottom edge
        self.resize(min(int(config.get('width') or 1040), room.width() - 16),
                    min(int(config.get('height') or 740), room.height() - 40))
        if screen:
            self.move(x, y)
