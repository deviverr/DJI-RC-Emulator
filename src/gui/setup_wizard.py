"""
The setup guide: what the computer needs and how to connect the controller.
"""
import importlib.util
import os
import sys
import subprocess

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea, QStackedWidget,
    QVBoxLayout, QWidget,
)

from src.adb_transport import adb_install_hint
from src.gui.controls import label
from src.version import __app_name__, __author__, __kofi__, __website__

# Resolved at import time
def _get_icon_dir():
    if getattr(sys, 'frozen', False):
        # PyInstaller puts data files in sys._MEIPASS (_internal dir)
        meipass = getattr(sys, '_MEIPASS', os.path.dirname(sys.executable))
        return meipass
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_ICON_DIR = _get_icon_dir()
_ICON_PATH = os.path.join(_ICON_DIR, "icon.ico")
_PNG_PATH = os.path.join(_ICON_DIR, "DJI_RC_Icon_12x12.png")


def _icon_pixmap(size: int = 64) -> QPixmap | None:
    for path in (_PNG_PATH, _ICON_PATH):
        if os.path.exists(path):
            px = QPixmap(path)
            if not px.isNull():
                return px.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return None


def _open_url(url: str):
    """Open a URL in the default browser — works on Windows, macOS and Linux."""
    try:
        if sys.platform == 'win32':
            os.startfile(url)  # noqa: S606 - Windows only
        elif sys.platform == 'darwin':
            subprocess.Popen(['open', url])
        else:
            subprocess.Popen(['xdg-open', url])
    except Exception:
        pass


class SetupWizard(QDialog):
    """A short guide, shown on the first run and from Settings -> App."""

    def __init__(self, missing: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{__app_name__}: setup guide")
        self.setMinimumSize(600, 560)
        icon = _icon_pixmap(48)
        if icon:
            self.setWindowIcon(QIcon(icon))
        self._missing = missing
        self._stack = QStackedWidget()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(34, 28, 34, 22)
        layout.setSpacing(18)
        layout.addWidget(self._stack, stretch=1)
        bar = QHBoxLayout()
        self._back_btn = QPushButton("Back")
        self._back_btn.clicked.connect(self._go_back)
        self._page_label = label("", "soft", wrap=False)
        self._page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._skip_btn = QPushButton("Skip")
        self._skip_btn.clicked.connect(self.accept)
        self._next_btn = QPushButton("Next")
        self._next_btn.setObjectName("primary")
        self._next_btn.setDefault(True)
        self._next_btn.clicked.connect(self._go_next)
        bar.addWidget(self._back_btn)
        bar.addWidget(self._page_label, stretch=1)
        bar.addWidget(self._skip_btn)
        bar.addWidget(self._next_btn)
        layout.addLayout(bar)

        for page in (self._welcome_page(), self._deps_page(), self._connect_page()):
            scroll = QScrollArea()      # large system fonts need more room
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setStyleSheet("QScrollArea, #page { background: transparent; }")
            page.setObjectName("page")
            scroll.setWidget(page)
            self._stack.addWidget(scroll)
        self._update_nav()

    @staticmethod
    def _page(title: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(6)
        layout.addWidget(label(title, "heading"))
        return page, layout

    @staticmethod
    def _item(layout: QVBoxLayout, title: str, text: str):
        layout.addSpacing(14)
        layout.addWidget(label(title, "section"))
        layout.addWidget(label(text, "soft"))

    def _welcome_page(self) -> QWidget:
        page, layout = self._page("Fly simulators with your DJI RC")
        icon = _icon_pixmap(84)
        if icon:
            picture = QLabel()
            picture.setPixmap(icon)
            layout.insertWidget(0, picture)
            layout.insertSpacing(1, 8)
        layout.addWidget(label("The app reads the sticks, dials and buttons of your controller over USB "
                               "and shows them to games as an Xbox or PlayStation controller.", "soft"))
        self._item(layout, "What happens next",
                   "First you see what this computer still needs, then how to connect the controller. "
                   "You can open this guide again under Settings, App.")
        self._item(layout, f"Made by {__author__}", f"{__website__}\nSupport the work: {__kofi__}")
        layout.addStretch(1)
        return page

    def _deps_page(self) -> QWidget:
        page, layout = self._page("What this computer needs")

        if sys.platform == 'win32':
            missing = self._missing.get('vigem')
            self._item(layout, "Virtual gamepad: " + ("not installed" if missing else "ready"),
                       "The ViGEmBus driver makes the gamepad that games see."
                       + (" Install it, then restart this app." if missing else ""))
            if missing:
                installer = os.path.join(_get_icon_dir(), "ViGEmBus_Setup_x64.msi")
                if os.path.exists(installer):
                    self._add_button(layout, "Install ViGEmBus", lambda: self._run_vigem_installer(installer))
                else:
                    self._add_button(layout, "Open the ViGEmBus page", lambda: _open_url(
                        "https://github.com/nefarius/ViGEmBus/releases"))
        elif sys.platform == 'darwin':
            missing = self._missing.get('virtual_hid')
            self._item(layout, "Virtual gamepad: " + ("not available" if missing else "ready"),
                       "This copy of the app has no signed gamepad helper. The controller still "
                       "connects and the sticks move here, but games do not see it."
                       if missing else
                       "Games see an Xbox or PlayStation controller. The first time, macOS asks you to turn on "
                       "DJI RC Emulator under Privacy & Security, Accessibility.")

        packages = self._missing.get('packages')
        if packages:
            self._item(layout, "Python packages: some are missing", ", ".join(packages))
            self._install_btn = self._add_button(layout, "Install the packages", self._install_packages)

        missing = self._missing.get('adb')
        self._item(layout, "ADB from Google: " + ("not found" if missing else "ready"),
                   "An RC Pro sends its buttons and its fast stick movements only over ADB. "
                   "The DJI RC and the RC-N1 work without it."
                   + (f" To install it, run in a terminal:\n{adb_install_hint()}" if missing else ""))
        self._item(layout, "On a controller with a screen",
                   "Open Settings, About, and tap the build number until developer mode turns on. "
                   "Then turn on USB debugging under Developer options.")
        layout.addStretch(1)
        return page

    def _connect_page(self) -> QWidget:
        page, layout = self._page("Connect the controller")
        self._item(layout, "1. Plug it in",
                   "Turn the controller on and plug a USB-C cable into its bottom port. "
                   "The port on top is often only for the phone or for charging.")
        self._item(layout, "2. Allow this computer",
                   "A controller with a screen asks whether to allow USB debugging. Tap Allow.")
        self._item(layout, "3. Move the sticks",
                   "The app connects by itself. The sticks on the screen move with yours. "
                   "If something is missing, the app says what and helps.")
        self._item(layout, "4. Start the game",
                   "Choose the gamepad in the game's settings. Click a stick or a button in this app "
                   "to change what it does.")
        layout.addStretch(1)
        return page

    @staticmethod
    def _add_button(layout: QVBoxLayout, text: str, on_click) -> QPushButton:
        button = QPushButton(text)
        button.clicked.connect(lambda: on_click())
        layout.addSpacing(4)
        layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignLeft)
        return button

    def _run_vigem_installer(self, msi_path: str):
        """Run the bundled ViGEm Bus installer."""
        try:
            subprocess.Popen(['msiexec', '/i', msi_path], shell=False)
            QMessageBox.information(
                self, "ViGEm Installer",
                "The ViGEm Bus Driver installer has been launched.\n"
                "Follow its prompts, then restart this application."
            )
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to launch installer: {e}")

    def _install_packages(self):
        """Attempt to install missing Python packages."""
        self._install_btn.setEnabled(False)
        self._install_btn.setText("Installing...")
        try:
            result = subprocess.run(
                [sys.executable, "-m", "pip", "install", "-r", "requirements.txt"],
                capture_output=True, text=True, timeout=120
            )
            if result.returncode == 0:
                QMessageBox.information(self, "Success", "All packages installed successfully!")
                self._install_btn.setText("Installed")
            else:
                QMessageBox.warning(self, "Warning",
                    f"Some packages may have failed:\n\n{result.stderr[:500]}")
                self._install_btn.setText("Retry Install")
                self._install_btn.setEnabled(True)
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Install failed: {e}")
            self._install_btn.setText("Retry Install")
            self._install_btn.setEnabled(True)

    def _go_next(self):
        idx = self._stack.currentIndex()
        if idx < self._stack.count() - 1:
            self._stack.setCurrentIndex(idx + 1)
        else:
            self.accept()
        self._update_nav()

    def _go_back(self):
        idx = self._stack.currentIndex()
        if idx > 0:
            self._stack.setCurrentIndex(idx - 1)
        self._update_nav()

    def _update_nav(self):
        idx = self._stack.currentIndex()
        total = self._stack.count()
        self._page_label.setText(f"{idx + 1} of {total}")
        self._back_btn.setVisible(idx > 0)
        self._skip_btn.setVisible(idx < total - 1)
        self._next_btn.setText("Done" if idx == total - 1 else "Next")


def check_missing_deps() -> dict:
    """Check for missing dependencies. Returns dict of what's missing."""
    missing = {}

    # In frozen builds, all packages are bundled — skip package check
    if not getattr(sys, 'frozen', False):
        missing_pkgs = []
        required = [
            ("PySide6", "PySide6"),
            ("pyserial", "serial"),
            ("pyusb", "usb"),
            ("libusb", "libusb"),
        ]
        if sys.platform == 'win32':
            required.insert(1, ("vgamepad", "vgamepad"))
        for pkg, import_name in required:
            # Only look the package up. Importing vgamepad connects to the ViGEm
            # driver and raises RuntimeError when that is not installed.
            if importlib.util.find_spec(import_name) is None:
                missing_pkgs.append(pkg)
        if missing_pkgs:
            missing['packages'] = missing_pkgs

    # ADB powers the real-time transport on smart controllers
    try:
        from src.adb_transport import is_adb_available
        if not is_adb_available():
            missing['adb'] = True
    except Exception:
        missing['adb'] = True

    if sys.platform == 'win32':
        # Importing vgamepad connects to the driver, so a successful import is
        # the proof that it is installed. ViGEmClient.dll says nothing: it ships
        # with this app.
        from src.gamepad import VGAMEPAD_AVAILABLE
        if not VGAMEPAD_AVAILABLE:
            missing['vigem'] = True
    elif sys.platform == 'darwin':
        # The bridge makes the gamepad; without it, probe whether macOS will
        # hand this process a virtual HID device directly
        try:
            from src.gamepad_macos import MacVirtualGamepad, find_bridge_binary
            if not find_bridge_binary():
                probe = MacVirtualGamepad("DJI RC Virtual Gamepad (probe)")
                probe.open()
                probe.close()
        except Exception:
            missing['virtual_hid'] = True

    return missing


def _state_dir() -> str:
    """Writable directory for the first-run flag (app bundles are read-only)."""
    from src.config_manager import user_data_dir
    path = user_data_dir()
    os.makedirs(path, exist_ok=True)
    return path


def should_show_wizard() -> bool:
    """Check if this is the first run (no .setup_done flag file)."""
    flag = os.path.join(_state_dir(), ".setup_done")
    return not os.path.exists(flag)


def mark_setup_done():
    """Mark setup as complete so wizard doesn't show again."""
    flag = os.path.join(_state_dir(), ".setup_done")
    with open(flag, 'w') as f:
        f.write("1")
