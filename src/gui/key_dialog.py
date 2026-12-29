"""A small window that waits for a key or shortcut."""
import sys

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QDialog, QPushButton, QVBoxLayout

from src import keys
from src.assignments import action_name
from src.gui.controls import label

_MAC = sys.platform == 'darwin'
# Qt calls the Mac's Command key Control, and the other way round
_MODIFIER_KEYS = {
    Qt.Key.Key_Shift: 'Shift', Qt.Key.Key_Alt: 'Alt', Qt.Key.Key_AltGr: 'Alt',
    Qt.Key.Key_Control: 'Cmd' if _MAC else 'Ctrl', Qt.Key.Key_Meta: 'Ctrl' if _MAC else 'Cmd',
}


class KeyDialog(QDialog):
    """exec(), then read action. Every key counts, Esc too: only the mouse cancels."""

    def __init__(self, control: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose a key")
        self.setMinimumWidth(380)
        self.action = ""
        self._modifiers: set[str] = set()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 26, 30, 22)
        layout.setSpacing(8)
        layout.addWidget(label("Press a key or shortcut", "heading"))
        layout.addWidget(label(control, "soft"))
        self.shown = label("\u2026", "section", wrap=False)
        self.shown.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.shown.setMinimumHeight(64)
        layout.addWidget(self.shown)
        cancel = QPushButton("Cancel")
        cancel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        layout.addWidget(cancel, alignment=Qt.AlignmentFlag.AlignRight)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFocus()

    def event(self, event):
        if event.type() == QEvent.Type.ShortcutOverride:
            event.accept()          # not a shortcut of this app
            return True
        if event.type() == QEvent.Type.WindowDeactivate:
            self._modifiers.clear()     # released in another window, as after Alt+Tab
            self.shown.setText("\u2026")
        return super().event(event)

    def focusNextPrevChild(self, _next):
        return False                # Tab is a key like any other

    def keyPressEvent(self, event):
        event.accept()
        if event.isAutoRepeat():
            return
        modifier = _MODIFIER_KEYS.get(event.key())
        if modifier:
            self._modifiers.add(modifier)
            self.shown.setText(action_name("key:" + self._joined()) + " + \u2026")
            return
        # The place of the key, whatever the keyboard layout prints on it
        name = keys.key_name(event.nativeVirtualKey() if _MAC else event.nativeScanCode())
        if name:
            self._take(self._joined(name))
        else:
            self.shown.setText("This key cannot be used")

    def keyReleaseEvent(self, event):
        event.accept()
        modifier = _MODIFIER_KEYS.get(event.key())
        if modifier in self._modifiers and not event.isAutoRepeat():
            self._take(self._joined())      # a modifier alone, such as Shift to run

    def _joined(self, *names: str) -> str:
        return "+".join([name for name in keys.MODIFIERS if name in self._modifiers] + list(names))

    def _take(self, names: str):
        self.action = "key:" + names
        self.accept()
