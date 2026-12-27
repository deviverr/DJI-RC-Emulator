"""The log screen: what the app has been doing, to read, copy or save."""
import html
import logging
import os

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from src.app_log import KEEP, log_path, memory_log
from src.config_manager import user_data_dir
from src.gui import MONO_FONT_FAMILY, controls
from src.gui.controls import Choice, Switch, label


class LogView(QWidget):
    detailed_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._last = self._cleared = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 18)
        layout.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(label("Log", "heading", wrap=False))
        top.addStretch(1)
        self.detailed = Switch("Record more details", False)
        self.detailed.setSizePolicy(self.detailed.sizePolicy().Policy.Fixed,
                                    self.detailed.sizePolicy().Policy.Fixed)
        self.detailed.clicked.connect(self.detailed_changed)
        top.addWidget(self.detailed)
        top.addSpacing(10)
        self.level = Choice([("All messages", logging.NOTSET), ("Warnings and errors", logging.WARNING)])
        self.level.setAccessibleName("Which messages to show")
        self.level.currentIndexChanged.connect(self.reload)
        top.addWidget(self.level)
        layout.addLayout(top)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setMaximumBlockCount(KEEP * 2)
        self.text.setAccessibleName("Log")
        self.text.setStyleSheet(f"font-family: '{MONO_FONT_FAMILY}'; font-size: 12px;")
        layout.addWidget(self.text, stretch=1)
        bottom = QHBoxLayout()
        for text, action in (("Copy all", self._copy), ("Save as\u2026", self._save),
                             ("Clear", self._clear), ("Open the log folder", self._open_folder)):
            button = QPushButton(text)
            button.clicked.connect(action)
            bottom.addWidget(button)
        self.note = label("", "soft")
        bottom.addSpacing(10)
        bottom.addWidget(self.note, stretch=1)
        layout.addLayout(bottom)
        # Reading the store now and then keeps the logging threads free of Qt
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._append_new)

    def showEvent(self, event):
        self.reload()
        self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()

    def reload(self):
        """Show everything again, for another filter or another theme."""
        self.text.clear()
        self._last = self._cleared
        self._append_new()
        self.text.moveCursor(QTextCursor.MoveOperation.End)

    def _append_new(self):
        entries = memory_log.since(self._last)
        if not entries:
            return
        self._last = entries[-1][0]
        lines = []
        for _, level, text in entries:
            if level >= self.level.currentData():
                text = html.escape(text).replace('  ', ' &nbsp;').replace('\n', '<br>')
                lines.append(f'<span style="color: {controls.palette.accent}">{text}</span>'
                             if level >= logging.WARNING else text)
        if lines:
            self.text.appendHtml('<br>'.join(lines))    # follows the end if it was there

    def _copy(self):
        QApplication.clipboard().setText(self.text.toPlainText())
        self.note.setText("Copied")

    def _clear(self):
        self._cleared = self._last
        self.text.clear()
        self.note.setText("Cleared here. The file keeps everything.")

    def _save(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save the log", "DJI RC Emulator log.txt", "Text (*.txt)")
        if not path:
            return
        try:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(self.text.toPlainText() + '\n')
            self.note.setText(f"Saved as {os.path.basename(path)}")
        except OSError as e:
            self.note.setText(f"Could not save: {e.strerror or e}")

    def _open_folder(self):
        folder = os.path.dirname(log_path()) or user_data_dir()
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
