"""
DJI RC Controller Emulator for FPV Simulators (Liftoff, etc.)
Main entry point — wires together serial connection, input processing,
virtual gamepad, and GUI.
"""
import sys
import os
import logging
import platform
import time

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont, QIcon
from PySide6.QtCore import Qt, QTimer

from src import app_log, controllers
from src.version import __version__, __app_name__
from src.config_manager import ConfigManager
from src.rc_connection import RCConnection
from src.input_processor import InputProcessor
from src.assignments import Assignments
from src.gamepad import VirtualGamepad, GAMEPAD_AVAILABLE, BACKEND, unavailable_message
from src.usb_transport import load_custom_pids
from src.gui import UI_FONT_FAMILIES
from src.gui.main_window import MainWindow
from src.gui.setup_wizard import (
    SetupWizard, check_missing_deps, should_show_wizard, mark_setup_done,
)

logger = logging.getLogger("main")

# Upper bound on how often RC samples are handed to the GUI thread.
GUI_EMIT_INTERVAL = 1.0 / 60.0


class Application:
    """Ties together all components of the DJI RC Emulator."""

    def __init__(self):
        self.config_mgr = ConfigManager()
        self.config = self.config_mgr.load()
        app_log.set_detailed(self.config.get('detailed_log', False))

        # Load custom USB PIDs from config
        custom_pids = self.config.get('custom_usb_pids', [])
        if custom_pids:
            load_custom_pids(custom_pids)

        self.input_proc = InputProcessor()
        self.input_proc.load_from_config(self.config)

        self.gamepad = VirtualGamepad()
        self.gamepad.load_from_config(self.config)

        self.assignments = Assignments(self._on_app_action)
        self.assignments.load(self.config['button_mapping'])
        self._paused = False        # nothing reaches the games

        self.rc = RCConnection()
        self.rc.set_poll_interval(self.config.get('poll_interval_ms', 5))
        self.rc.set_format_override(self.config.get('rc_model_override'))
        self.rc.set_reconnect_interval(self.config.get('reconnect_interval_s', 2.0))

        self.window: MainWindow | None = None
        self._icon_path: str | None = None
        self._last_gui_emit = 0.0
        self._gamepad_error = ""

    def run(self) -> int:
        # Windows: set the App User Model ID so the taskbar shows the correct icon
        if sys.platform == 'win32':
            try:
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                    'deviver.DJIRCEmulator.1'
                )
            except Exception:
                pass

        # macOS: name the process so the menu bar shows the app name, not "Python"
        if sys.platform == 'darwin':
            os.environ.setdefault('QT_MAC_WANTS_LAYER', '1')
            try:
                from src.gamepad_macos import stay_awake
                stay_awake()
            except Exception as e:
                logger.warning("macOS may slow the app down in the background: %s", e)

        app = QApplication(sys.argv)
        app.setApplicationName(__app_name__)
        app.setApplicationVersion(__version__)
        # Use the platform's native UI font rather than hard-coding Segoe UI.
        # Start from the current font: a bare QFont(family) is 12 pt everywhere.
        font = QFont(app.font())
        font.setFamilies(UI_FONT_FAMILIES)
        app.setFont(font)

        # Set application icon (prefer PNG — more reliable with Qt). The Mac app has
        # its icon already: one set here would replace it in the Dock.
        icons = ("DJI_RC_Icon_12x12.png", "icon.ico")
        if sys.platform == 'darwin':
            icons = () if getattr(sys, 'frozen', False) else ("icon.icns",)
        if getattr(sys, 'frozen', False):
            # PyInstaller puts data files in sys._MEIPASS (_internal dir)
            app_dirs = [getattr(sys, '_MEIPASS', ''), os.path.dirname(sys.executable)]
        else:
            app_dirs = [os.path.dirname(os.path.abspath(__file__))]
        for app_dir in app_dirs:
            found = False
            for icon_name in icons:
                candidate = os.path.join(app_dir, icon_name)
                if os.path.exists(candidate):
                    icon = QIcon(candidate)
                    if not icon.isNull():
                        app.setWindowIcon(icon)
                        self._icon_path = candidate
                        found = True
                        break
            if found:
                break

        # The window sets the theme, which the guide uses too
        self.window = MainWindow(self.config)
        self.window.restore_window_geometry(self.config.get('window', {}))

        # Wire up callbacks. Before the guide: the window looks for controllers
        # while that is open, and what it finds has to be saved.
        self.window.on_connect_clicked = self._on_connect
        self.window.on_disconnect_clicked = self._on_disconnect
        self.window.settings_changed.connect(self._apply_settings)
        self.window.guide_wanted.connect(self._show_guide)
        self.window.pause_wanted.connect(self._set_paused)
        app.applicationStateChanged.connect(self._on_app_state)

        # Show the setup guide on the first run
        if should_show_wizard():
            self._show_guide()
            mark_setup_done()

        # Wire up RC connection callbacks (thread-safe via Qt signals)
        self.rc.on_stick_data = self._on_stick_data
        self.rc.on_connection_changed = self._on_connection_changed
        self.rc.on_error = self._on_error

        # Gamepad error callback
        self.gamepad.on_error = self._on_gamepad_error

        # Initialize virtual gamepad
        if GAMEPAD_AVAILABLE:
            self.gamepad.initialize()
        else:
            logger.warning(unavailable_message())
        self._show_gamepad_status()

        # Stats timer — update stats bar once per second
        self._stats_timer = QTimer()
        self._stats_timer.timeout.connect(self._update_stats)
        self._stats_timer.start(1000)

        # Make sure we clean up on exit
        app.aboutToQuit.connect(self._cleanup)

        self.window.show()

        # Auto-connect on launch. RCConnection retries on its own interval, so
        # this also picks up an RC plugged in after the app is already open.
        if self.config.get('auto_connect', True):
            QTimer.singleShot(0, self._auto_connect)

        # Force-set Win32 HICON on the HWND (ensures taskbar + title bar icon)
        self._force_win32_icon()

        return app.exec()

    def _show_guide(self):
        SetupWizard(check_missing_deps(), self.window).exec()

    def _show_gamepad_status(self):
        if self.gamepad.is_initialized:
            self.window.set_gamepad_state('ready')
        elif self.gamepad.needs_permission:
            self.window.set_gamepad_state('permission')
        elif not GAMEPAD_AVAILABLE and sys.platform == 'win32':
            self.window.set_gamepad_state('missing')
        else:
            self.window.set_gamepad_state('unavailable', self._gamepad_error)

    def _force_win32_icon(self):
        """Use Win32 API to set the icon directly on the HWND — ensures taskbar icon."""
        if sys.platform != 'win32' or not self._icon_path or not self.window:
            return
        # Win32 needs .ico for HICON; if we only have .png, skip (Qt handles it)
        ico_path = None
        if getattr(sys, 'frozen', False):
            search_dirs = [getattr(sys, '_MEIPASS', ''), os.path.dirname(sys.executable)]
        else:
            search_dirs = [os.path.dirname(os.path.abspath(__file__))]
        for d in search_dirs:
            candidate = os.path.join(d, "icon.ico")
            if os.path.exists(candidate):
                ico_path = candidate
                break
        if not ico_path:
            return
        try:
            import ctypes
            hwnd = int(self.window.winId())
            # LoadImageW: type=1 (IMAGE_ICON), flags=0x10 (LR_LOADFROMFILE)
            hicon = ctypes.windll.user32.LoadImageW(None, ico_path, 1, 0, 0, 0x00000010)
            if hicon:
                WM_SETICON = 0x0080
                ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, 1, hicon)  # ICON_BIG
                ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, 0, hicon)  # ICON_SMALL
        except Exception:
            pass

    def _auto_connect(self):
        """Start the RC connection without waiting for a click on Connect."""
        logger.info("Auto-connect enabled — searching for an RC")
        self._on_connect(None)

    def _on_connect(self, device_info: dict | None):
        """Handle connect button click. device_info is None (auto) or a dict."""
        if device_info is None:
            self.rc.set_device_override(None)
        elif isinstance(device_info, dict):
            self.rc.set_device_override(device_info)
        else:
            # Legacy: plain string COM port
            self.rc.set_port_override(device_info)
        self.rc.start()
        if self.window:
            self.window.set_connecting(True)

    def _on_disconnect(self):
        """Handle disconnect button click."""
        self.rc.stop()

    def _on_stick_data(self, raw_data: dict):
        """Called from RC thread with raw stick data. Process and push to gamepad."""
        processed = self.input_proc.process(raw_data)
        for_games = self.assignments.update(processed, self._paused)

        # Push every sample to the virtual gamepad — no background thread,
        # no dropped input.
        if self.gamepad.is_initialized:
            self.gamepad.push({} if self._paused else for_games)

        # The GUI only needs display-rate updates. The RC streams ~300 packets/s;
        # queueing a cross-thread signal for each one floods the event loop and
        # makes the visualiser lag behind the sticks.
        if self.window:
            now = time.monotonic()
            if now - self._last_gui_emit >= GUI_EMIT_INTERVAL:
                self._last_gui_emit = now
                self.window.stick_data_received.emit(processed)

    def _on_connection_changed(self, connected: bool, port: str):
        """Called on connect/disconnect, from the RC thread or from stop()."""
        if not connected:
            # Let go of everything: a game would otherwise keep flying with the
            # last stick position and the last held button.
            self.input_proc.reset()
            self.assignments.update({})
            self.gamepad.push({})
        if self.window:
            if connected:
                kind = controllers.identify(self.rc.model_name) or 'other'
                self.window.controller_found.emit(kind, self.rc.transport)
            self.window.connection_changed.emit(connected, port)

    def _on_app_action(self, name: str):
        """A control with a function of the app was used. Called from the RC thread."""
        if name == 'pause':
            self._set_paused(not self._paused)
        elif self.window:
            self.window.profile_step_wanted.emit(1 if name == 'next_profile' else -1)

    def _set_paused(self, paused: bool):
        self._paused = paused
        if paused:
            self.assignments.release()
        logger.info("Control %s", "paused" if paused else "resumed")
        if self.window:
            self.window.paused_changed.emit(paused)

    def _on_app_state(self, state):
        """Keys go to the window in front, so none while that is our own."""
        self.assignments.mute(state == Qt.ApplicationState.ApplicationActive)

    def _on_error(self, message: str):
        """Called from the RC thread, which has logged the message already."""
        if self.window:
            self.window.error_received.emit(message)

    def _on_gamepad_error(self, message: str):
        logger.error(message)
        self._gamepad_error = message.strip().splitlines()[0] if message.strip() else ""

    def _apply_settings(self, new_settings: dict):
        """Take over settings that were changed in the window."""
        self.config_mgr.update(new_settings)
        self.config = self.config_mgr.config

        # Reload all components with new settings
        self.input_proc.load_from_config(self.config)
        # First: a dial that is still turned must not press its new button
        self.assignments.load(self.config['button_mapping'])
        self.gamepad.load_from_config(self.config)
        if self.gamepad.switch_kind() and self.window:
            self._show_gamepad_status()
        self.rc.set_poll_interval(self.config.get('poll_interval_ms', 5))
        self.rc.set_format_override(self.config.get('rc_model_override'))
        self.rc.set_reconnect_interval(self.config.get('reconnect_interval_s', 2.0))

        # Reload custom PIDs
        custom_pids = self.config.get('custom_usb_pids', [])
        if custom_pids:
            load_custom_pids(custom_pids)

        app_log.set_detailed(self.config.get('detailed_log', False))
        if self.window:
            self.window.set_config(self.config)
        logger.info("Settings saved: %s", ", ".join(sorted(new_settings)))

    def _update_stats(self):
        """Push connection stats to the main window (called at 1 Hz)."""
        if self.window and self.gamepad.retry_after_permission():
            self._show_gamepad_status()
        if self.window and self.rc.connected:
            self.window.update_stats(
                self.rc.packets_per_sec,
                self.rc.model_name,
                self.rc.connect_elapsed,
            )

    def _cleanup(self):
        """Clean shutdown of all components."""
        logger.info("Shutting down...")

        # Save window geometry
        if self.window:
            geo = self.window.get_window_geometry()
            self.config_mgr.update({'window': geo})

        self.rc.stop()
        self.assignments.update({})     # no key may stay pressed
        self.gamepad.stop()
        logger.info("Shutdown complete")


def main():
    app_log.start_logging()
    logger.info("%s %s on %s", __app_name__, __version__, platform.platform())
    app = Application()
    sys.exit(app.run())


if __name__ == "__main__":
    main()
