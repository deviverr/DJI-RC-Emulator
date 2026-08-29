"""GUI package for DJI RC Emulator."""
import sys

# Qt resolves the first family that exists on the system, so a stack keeps the
# native look on every platform: Segoe UI on Windows, San Francisco on macOS,
# and whatever the desktop provides elsewhere.
UI_FONT_STACK = "'Segoe UI', '.AppleSystemUIFont', 'SF Pro Text', 'Helvetica Neue', sans-serif"

# Monospace family used for numeric read-outs.
if sys.platform == 'darwin':
    UI_FONT_FAMILY = ".AppleSystemUIFont"
    MONO_FONT_FAMILY = "Menlo"
elif sys.platform == 'win32':
    UI_FONT_FAMILY = "Segoe UI"
    MONO_FONT_FAMILY = "Consolas"
else:
    UI_FONT_FAMILY = "Sans Serif"
    MONO_FONT_FAMILY = "Monospace"
