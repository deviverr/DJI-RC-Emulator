# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec file for DJI RC Emulator.

Cross-platform: bundles libusb everywhere, vgamepad/ViGEm on Windows, and
produces a .app bundle on macOS.

Usage:
    pyinstaller DJI_RC_Emulator.spec --noconfirm
    or  build.bat  (Windows)  /  ./build.sh  (macOS, Linux)
"""
import importlib.util
import os
import sys
from pathlib import Path

sys.path.insert(0, SPECPATH)
from src.version import __version__

block_cipher = None


# ── Locate libusb DLL ──────────────────────────────────────────────────────────
IS_MACOS = sys.platform == 'darwin'
IS_WINDOWS = sys.platform == 'win32'


def find_libusb_dll():
    """Find the libusb-1.0 shared library shipped in the libusb Python package."""
    import platform as _platform
    try:
        import libusb as _lb
    except ImportError:
        return None
    pkg_dir = Path(_lb.__file__).parent
    machine = _platform.machine().lower()
    if IS_WINDOWS:
        candidates = [pkg_dir / '_platform' / 'windows' / a / 'libusb-1.0.dll'
                      for a in ('x86_64', 'x86', 'arm64')]
    elif IS_MACOS:
        arches = ['arm64', 'x86_64'] if machine in ('arm64', 'aarch64') else ['x86_64', 'arm64']
        candidates = [pkg_dir / '_platform' / 'macos' / a / 'libusb-1.0.dylib'
                      for a in arches]
    else:
        arch = {'x86_64': 'x86_64', 'amd64': 'x86_64', 'aarch64': 'aarch64',
                'arm64': 'aarch64', 'armv7l': 'armhf'}.get(machine, 'x86_64')
        candidates = [pkg_dir / '_platform' / 'linux' / arch / 'libusb-1.0.so']
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


# ── Locate vgamepad DLLs ──────────────────────────────────────────────────────
def find_vgamepad_dlls():
    """Find ViGEmClient DLL matching current architecture from vgamepad package."""
    import platform
    if not IS_WINDOWS:
        return []
    arch = "x64" if platform.architecture()[0] == "64bit" else "x86"
    dlls = []
    # Locate the package without importing it: the import connects to the ViGEm
    # driver and fails on a build machine that does not have it.
    spec = importlib.util.find_spec('vgamepad')
    if spec and spec.origin:
        pkg_dir = Path(spec.origin).parent
        candidate = pkg_dir / 'win' / 'vigem' / 'client' / arch / 'ViGEmClient.dll'
        if candidate.exists():
            # Preserve directory structure so vgamepad can find it at runtime
            rel_dest = str(Path('vgamepad') / 'win' / 'vigem' / 'client' / arch)
            dlls.append((str(candidate), rel_dest))
    return dlls


# ── Collect binaries ──────────────────────────────────────────────────────────
binaries = []

libusb_dll = find_libusb_dll()
if libusb_dll:
    print(f"Found libusb DLL: {libusb_dll}")
    binaries.append((libusb_dll, '.'))

for dll_path, dll_dest in find_vgamepad_dlls():
    print(f"Found vgamepad DLL: {dll_path} -> {dll_dest}")
    binaries.append((dll_path, dll_dest))


# ── Analysis ──────────────────────────────────────────────────────────────────
a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=binaries,
    datas=[
        ('icon.ico', '.'),
        ('DJI_RC_Icon_12x12.png', '.'),
    ] + ([('icon.icns', '.')] if os.path.exists('icon.icns') else [])
      + ([('ViGEmBus_Setup_x64.msi', '.')]
         if IS_WINDOWS and os.path.exists('ViGEmBus_Setup_x64.msi') else []),
    hiddenimports=[
        'usb.backend.libusb1',
        'usb.backend.libusb0',
        'usb.core',
        'usb.util',
        'serial.tools.list_ports',
        'PySide6.QtCore',
        'PySide6.QtGui',
        'PySide6.QtWidgets',
    ] + (['serial.tools.list_ports_windows', 'vgamepad'] if IS_WINDOWS
         else ['serial.tools.list_ports_posix']),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter',
        'matplotlib',
        'numpy',
        'scipy',
        'PIL',
        'pandas',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='DJI RC Emulator',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=not IS_MACOS,          # UPX corrupts macOS signatures
    console=False,
    disable_windowed_traceback=False,
    icon='icon.icns' if IS_MACOS else 'icon.ico',
    target_arch=None,
    # Ad-hoc sign on macOS unless a real identity is provided via the
    # CODESIGN_IDENTITY env var; ENTITLEMENTS_FILE lets you attach
    # com.apple.developer.hid.virtual.device (see docs/MACOS_GAMEPAD.md).
    codesign_identity=os.environ.get('CODESIGN_IDENTITY') if IS_MACOS else None,
    entitlements_file=os.environ.get('ENTITLEMENTS_FILE') if IS_MACOS else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=not IS_MACOS,
    upx_exclude=[],
    name='DJI RC Emulator',
)

if IS_MACOS:
    app = BUNDLE(
        coll,
        name='DJI RC Emulator.app',
        icon='icon.icns',
        bundle_identifier='art.deviver.djircemulator',
        info_plist={
            'CFBundleName': 'DJI RC Emulator',
            # Behind a game macOS would put the app to sleep, and the gamepad with it
            'LSAppNapIsDisabled': True,
            'CFBundleDisplayName': 'DJI RC Emulator',
            'CFBundleShortVersionString': __version__,
            'CFBundleVersion': __version__,
            'NSHighResolutionCapable': True,
            'LSMinimumSystemVersion': '14.4',   # what Qt 6.12 is built for
            # macOS asks the user before letting the app talk to USB devices
            'NSHumanReadableCopyright': 'MIT License - deviver',
        },
    )
