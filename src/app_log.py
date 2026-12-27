"""
The app's own log: kept in memory for the log screen and in a file for later.

The packaged app has no console, so without this nobody could see what happened.
"""
import logging
import logging.handlers
import os
import threading
from collections import deque

from src.config_manager import user_data_dir

FORMAT = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")
FILE_FORMAT = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
KEEP = 3000


class MemoryLog(logging.Handler):
    """The latest messages as (number, level, text). Safe to use from any thread."""

    def __init__(self):
        super().__init__()
        self.setFormatter(FORMAT)
        self._entries: deque = deque(maxlen=KEEP)
        self._count = 0
        self._guard = threading.Lock()

    def emit(self, record: logging.LogRecord):
        try:
            text = self.format(record)
        except Exception:
            self.handleError(record)
            return
        with self._guard:
            self._count += 1
            self._entries.append((self._count, record.levelno, text))

    def since(self, number: int) -> list[tuple[int, int, str]]:
        """Entries newer than the given number."""
        with self._guard:
            if number >= self._count:
                return []
            return [entry for entry in self._entries if entry[0] > number]


memory_log = MemoryLog()


def log_path() -> str:
    return os.path.join(user_data_dir(), "app.log")


def start_logging():
    """Send all messages to memory, to the log file and to the console, if any."""
    root = logging.getLogger()
    if memory_log in root.handlers:
        return
    logging.basicConfig(level=logging.INFO, datefmt="%H:%M:%S",
                        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
    root.addHandler(memory_log)
    try:
        os.makedirs(user_data_dir(), exist_ok=True)
        file = logging.handlers.RotatingFileHandler(
            log_path(), maxBytes=1_000_000, backupCount=1, encoding='utf-8', delay=True)
        file.setFormatter(FILE_FORMAT)
        root.addHandler(file)
    except OSError as e:
        root.warning("No log file: %s", e)


def set_detailed(on: bool):
    """Also record debug messages."""
    logging.getLogger().setLevel(logging.DEBUG if on else logging.INFO)
    logging.getLogger('usb').setLevel(logging.INFO)     # pyusb reports every transfer
