"""GUI package for DJI RC Emulator."""
import sys

# The first family that exists is used. Bahnschrift ships with Windows 10 and
# matches the lettering on the controller; elsewhere the system font is used.
if sys.platform == 'darwin':
    UI_FONT_FAMILIES = [".AppleSystemUIFont", "Helvetica Neue"]
    MONO_FONT_FAMILY = "Menlo"
elif sys.platform == 'win32':
    UI_FONT_FAMILIES = ["Bahnschrift", "Segoe UI"]
    MONO_FONT_FAMILY = "Consolas"
else:
    UI_FONT_FAMILIES = ["Noto Sans", "DejaVu Sans", "Sans Serif"]
    MONO_FONT_FAMILY = "Monospace"

UI_FONT_STACK = ', '.join(f"'{family}'" for family in UI_FONT_FAMILIES)
