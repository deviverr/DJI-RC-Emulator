"""Colours and the style sheet of the interface, taken from the controller itself."""
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication

from src.gui import UI_FONT_STACK


@dataclass(frozen=True)
class Palette:
    dark: bool
    bg: str         # window
    panel: str      # side panel, inputs
    button: str
    ink: str
    soft: str       # secondary text
    line: str
    accent: str
    on_accent: str
    # The drawing of the controller
    body: str
    body_top: str
    ring: str
    pad: str        # dials, shoulder buttons, grips


LIGHT = Palette(False, '#eceeed', '#ffffff', '#ffffff', '#17191a', '#565c5e', '#c5c9c8',
                '#d94a05', '#ffffff', '#bfc1be', '#cfd1ce', '#d9dbd8', '#1f2020')
DARK = Palette(True, '#191b1c', '#222526', '#2b2e2f', '#f0f1f0', '#a3a9aa', '#3a3e3f',
               '#ff6a24', '#160800', '#46494a', '#535657', '#65696a', '#2f3334')

# The controller's screen is black in both themes
SCREEN_ACCENT = '#ff6a24'
SCREEN_SOFT = '#c9cdcd'
SCREEN_DIM = '#9aa0a0'

THEMES = {'system': "Like the system", 'light': "Light", 'dark': "Dark"}


def palette_for(name: str) -> Palette:
    """The palette for a theme name from the config."""
    hints = QGuiApplication.styleHints()
    if hasattr(hints, 'setColorScheme'):        # Qt 6.8: also colours the title bar
        hints.setColorScheme({'light': Qt.ColorScheme.Light, 'dark': Qt.ColorScheme.Dark}
                             .get(name, Qt.ColorScheme.Unknown))
    if name == 'system':
        return DARK if hints.colorScheme() == Qt.ColorScheme.Dark else LIGHT
    return DARK if name == 'dark' else LIGHT


def style_sheet(p: Palette) -> str:
    return f"""
        QWidget {{ color: {p.ink}; font-family: {UI_FONT_STACK}; font-size: 14px; }}
        QMainWindow, QDialog, QMessageBox {{ background: {p.bg}; }}
        QToolTip {{ background: {p.panel}; color: {p.ink}; border: 1px solid {p.line}; padding: 4px; }}

        #bar {{ background: {p.bg}; border-top: 1px solid {p.line}; }}
        #side {{ background: {p.panel}; border-left: 1px solid {p.line}; }}
        #side QScrollArea, #side QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
        #soft {{ color: {p.soft}; }}
        #heading {{ font-size: 26px; font-weight: 600; }}
        #section {{ font-size: 15px; font-weight: 600; }}
        #error {{ color: {p.accent}; }}

        QPushButton {{ background: {p.button}; border: 1px solid {p.line}; border-radius: 18px;
                       min-height: 34px; padding: 0 17px; }}
        QPushButton:hover {{ border-color: {p.soft}; }}
        QPushButton:pressed {{ background: {p.line}; }}
        QPushButton:focus {{ border: 2px solid {p.accent}; padding: 0 16px; min-height: 32px; }}
        QPushButton:disabled {{ color: {p.soft}; }}
        QPushButton::menu-indicator {{ image: none; width: 0; }}
        QPushButton#menu {{ padding: 0 36px 0 17px; }}
        QPushButton#menu:focus {{ padding: 0 35px 0 16px; }}
        QPushButton#primary {{ background: {p.accent}; border-color: {p.accent}; color: {p.on_accent}; }}
        QPushButton#primary:focus {{ border-color: {p.ink}; }}
        QPushButton#link {{ background: transparent; border: none; color: {p.soft}; padding: 0;
                            text-align: left; min-height: 26px; }}
        QPushButton#link:hover, QPushButton#link:focus {{ color: {p.accent}; }}
        QPushButton#row {{ background: transparent; border: none; border-radius: 0; text-align: left;
                           border-bottom: 1px solid {p.line}; padding: 0 2px 20px 2px; min-height: 40px; }}
        QPushButton#row:hover, QPushButton#row:focus {{ color: {p.accent}; }}
        QPushButton#segment {{ background: {p.bg}; border-color: {p.bg}; color: {p.soft}; padding: 0 8px; }}
        QPushButton#segment:checked {{ background: {p.ink}; border-color: {p.ink}; color: {p.bg}; }}
        QPushButton#segment:focus {{ border: 2px solid {p.accent}; }}

        QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{ background: {p.button}; border: 1px solid {p.line};
            border-radius: 8px; min-height: 32px; padding: 0 10px; selection-background-color: {p.accent};
            selection-color: {p.on_accent}; }}
        QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {p.accent}; }}
        QComboBox#pill {{ border-radius: 18px; min-height: 34px; padding: 0 16px; }}
        QComboBox:disabled {{ color: {p.soft}; }}
        QComboBox::drop-down {{ border: none; width: 24px; }}
        QComboBox QAbstractItemView {{ background: {p.panel}; border: 1px solid {p.line}; outline: none;
            selection-background-color: {p.accent}; selection-color: {p.on_accent}; }}
        QComboBox QAbstractItemView::item:disabled {{ color: {p.soft}; }}
        QMenu {{ background: {p.panel}; border: 1px solid {p.line}; padding: 5px; }}
        QMenu::item {{ padding: 7px 26px 7px 12px; border-radius: 5px; }}
        QMenu::item:selected {{ background: {p.accent}; color: {p.on_accent}; }}
        QMenu::item:disabled {{ color: {p.soft}; }}
        QMenu::separator {{ height: 1px; background: {p.line}; margin: 5px 8px; }}

        QSlider {{ min-height: 24px; }}
        QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {p.line}; }}
        QSlider::sub-page:horizontal {{ height: 4px; border-radius: 2px; background: {p.accent}; }}
        QSlider::handle:horizontal {{ width: 10px; height: 10px; margin: -7px 0; border-radius: 9px;
            border: 4px solid {p.accent}; background: {p.panel}; }}
        QSlider::handle:horizontal:hover, QSlider::handle:horizontal:focus {{ background: {p.accent}; }}

        QPlainTextEdit {{ background: {p.panel}; border: 1px solid {p.line}; border-radius: 8px; padding: 6px;
            selection-background-color: {p.accent}; selection-color: {p.on_accent}; }}
        QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
        QScrollBar::handle:vertical {{ background: {p.line}; border-radius: 4px; min-height: 30px; margin: 0 1px; }}
        QScrollBar::handle:vertical:hover {{ background: {p.soft}; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
        QScrollBar:horizontal {{ background: transparent; height: 10px; }}
        QScrollBar::handle:horizontal {{ background: {p.line}; border-radius: 4px; min-width: 30px; }}
    """
