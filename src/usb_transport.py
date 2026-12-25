"""
USB bulk transport for DJI RC smart controllers (RM330, RC 2, etc.).
These controllers don't expose serial VCOM ports — they use raw USB bulk
endpoints for DUML communication.

Requires:
  - pyusb + libusb (pip install pyusb libusb)
  - Windows: WinUSB driver installed on the DJI BULK interface via Zadig
  - macOS / Linux: no driver install needed (libusb claims the interface directly).
    On macOS the DUML interface is vendor-specific, so no kernel driver holds it.
"""
import logging
import os
import platform
import sys
import threading
import time

logger = logging.getLogger(__name__)

# DJI USB vendor ID
DJI_VENDOR_ID = 0x2CA3

# Known DJI RC product IDs (add more as discovered)
DJI_PRODUCT_IDS = {
    0x1021: "DJI RC Pro Enterprise",
    0x1023: "DJI RC (RM330)",
    0x001F: "DJI RC-N1 / RC231",
    0x0036: "DJI RC-N1 (alt)",
    0x0047: "DJI RC 2",
    0x004B: "DJI RC Pro",
    0x0064: "DJI RC Pro 2",
    0x0082: "DJI RC-N2",
    0x0059: "DJI RC Motion",
    0x003B: "DJI RC-N3",
}


def load_custom_pids(pids: list):
    """
    Extend DJI_PRODUCT_IDS at runtime from user config.
    pids: list of int or hex-string values, e.g. [0x1234, "0x5678"]
    """
    for entry in pids:
        if isinstance(entry, str):
            try:
                pid = int(entry, 16)
            except ValueError:
                continue
        elif isinstance(entry, int):
            pid = entry
        else:
            continue
        if pid not in DJI_PRODUCT_IDS:
            DJI_PRODUCT_IDS[pid] = f"Custom Device (PID:{pid:#06x})"
            logger.info("Registered custom USB PID: %s", f"{pid:#06x}")


# Interface class/subclass/protocol for DUML bulk interface
DUML_INTERFACE_CLASS = 0xFF
DUML_INTERFACE_SUBCLASS = 0x43
DUML_INTERFACE_PROTOCOL = 0x01

# Try to import USB libraries
try:
    import usb.core
    import usb.util
    import usb.backend.libusb1

    # Locate the libusb-1.0 shared library. Search order:
    #   1. The copy shipped with this app (packaged builds), or the
    #      platform-specific binary in the `libusb` pip package (from source)
    #   2. Homebrew / system install (macOS, Linux)
    #   3. pyusb's own default discovery
    _backend = None

    def _bundled_libusb_paths() -> list:
        """Candidate paths of the libusb that comes with the app."""
        if getattr(sys, 'frozen', False):
            # DJI_RC_Emulator.spec puts the library at the top of the bundle
            return [os.path.join(getattr(sys, '_MEIPASS', ''), name) for name in
                    ('libusb-1.0.dll', 'libusb-1.0.dylib', 'libusb-1.0.so')]
        try:
            import libusb as _libusb_pkg
        except ImportError:
            return []
        pkg_dir = os.path.dirname(_libusb_pkg.__file__)
        machine = platform.machine().lower()
        if sys.platform == 'darwin':
            arches = ['arm64', 'x86_64'] if machine in ('arm64', 'aarch64') else ['x86_64', 'arm64']
            return [os.path.join(pkg_dir, '_platform', 'macos', a, 'libusb-1.0.dylib')
                    for a in arches]
        if sys.platform == 'win32':
            return [os.path.join(pkg_dir, '_platform', 'windows', a, 'libusb-1.0.dll')
                    for a in ('x86_64', 'x86', 'arm64')]
        arch_map = {
            'x86_64': 'x86_64', 'amd64': 'x86_64', 'i386': 'x86', 'i686': 'x86',
            'aarch64': 'aarch64', 'arm64': 'aarch64', 'armv7l': 'armhf',
            'ppc64le': 'ppc64le', 's390x': 's390x', 'riscv64': 'riscv64',
        }
        arch = arch_map.get(machine, 'x86_64')
        return [os.path.join(pkg_dir, '_platform', 'linux', arch, 'libusb-1.0.so')]

    def _system_libusb_paths() -> list:
        """Common system install locations for libusb."""
        if sys.platform == 'darwin':
            return [
                '/opt/homebrew/lib/libusb-1.0.0.dylib',   # Apple Silicon Homebrew
                '/opt/homebrew/lib/libusb-1.0.dylib',
                '/usr/local/lib/libusb-1.0.0.dylib',      # Intel Homebrew / MacPorts
                '/usr/local/lib/libusb-1.0.dylib',
                '/opt/local/lib/libusb-1.0.dylib',
            ]
        if sys.platform.startswith('linux'):
            return [
                '/usr/lib/x86_64-linux-gnu/libusb-1.0.so.0',
                '/usr/lib/aarch64-linux-gnu/libusb-1.0.so.0',
                '/usr/lib64/libusb-1.0.so.0',
                '/usr/lib/libusb-1.0.so.0',
            ]
        return []

    for _lib_path in _bundled_libusb_paths() + _system_libusb_paths():
        if os.path.exists(_lib_path):
            try:
                _backend = usb.backend.libusb1.get_backend(
                    find_library=lambda _x, _p=_lib_path: _p
                )
            except Exception:
                _backend = None
            if _backend is not None:
                logger.info("Using libusb1 backend: %s", _lib_path)
                break

    if _backend is None:
        # Fall back to pyusb's default discovery (ctypes.util.find_library)
        _backend = usb.backend.libusb1.get_backend()
        if _backend is not None:
            logger.info("Using libusb1 backend from system library path")

    PYUSB_AVAILABLE = _backend is not None
    if not PYUSB_AVAILABLE:
        logger.warning(
            "libusb1 backend not found — USB bulk mode unavailable. "
            "Install libusb (macOS: brew install libusb, Linux: apt install libusb-1.0-0)"
        )

except ImportError:
    PYUSB_AVAILABLE = False
    _backend = None
    logger.info("pyusb not installed — USB bulk mode unavailable")


# Scanning and connecting run in different threads. The lock stops a probing
# scan from holding the interface at the moment a connection wants it.
_usb_lock = threading.RLock()
_open_pids: set[int] = set()        # interfaces this app is using right now
_claim_failed: set[int] = set()     # result of the last probe, for quick scans


def claim_help_text() -> str:
    """Platform-specific guidance shown when the DUML interface can't be claimed."""
    if sys.platform == 'win32':
        return (
            "Install the WinUSB driver using Zadig:\n"
            "1. Download Zadig from https://zadig.akeo.ie/\n"
            "2. Options -> List All Devices\n"
            "3. Select the interface named 'BULK Interface' or '1023_MI01'\n"
            "4. Set target driver to 'WinUSB'\n"
            "5. Click 'Replace Driver'\n"
            "6. Unplug and replug the RC\n"
        )
    if sys.platform == 'darwin':
        return (
            "On macOS no driver install is needed, but something else is holding "
            "the interface. Try:\n"
            "1. Quit DJI Assistant 2, DJI Virtual Flight, Android File Transfer "
            "and any ADB server (adb kill-server)\n"
            "2. Unplug and replug the USB-C cable (bottom port on the RC)\n"
            "3. On the RC screen, pick the USB mode prompt if one appears\n"
            "4. If it still fails, the interface may be claimed by macOS - "
            "run the app once with sudo to confirm\n"
        )
    return (
        "On Linux add a udev rule so your user can claim the device:\n"
        '  SUBSYSTEM=="usb", ATTR{idVendor}=="2ca3", MODE="0666"\n'
        "Write it to /etc/udev/rules.d/99-dji.rules, then:\n"
        "  sudo udevadm control --reload-rules && sudo udevadm trigger\n"
    )


def is_usb_available() -> bool:
    """Check if USB bulk transport is available."""
    return PYUSB_AVAILABLE


def scan_dji_usb_devices(probe_claim: bool = True) -> list[dict]:
    """
    Scan for DJI USB devices.
    Returns list of dicts with device info and interface status.

    probe_claim: actually claim/release the DUML interface to prove it is
        usable. That is the reliable test, but it briefly takes the interface,
        so periodic background refreshes should pass False and only the
        explicit "Scan" action should pass True.
    """
    if not PYUSB_AVAILABLE:
        return []
    with _usb_lock:
        return _scan_dji_usb_devices(probe_claim)


def _scan_dji_usb_devices(probe_claim: bool) -> list[dict]:
    results = []
    try:
        devices = usb.core.find(find_all=True, idVendor=DJI_VENDOR_ID, backend=_backend)
        for dev in devices:
            try:
                info = {
                    'vid': dev.idVendor,
                    'pid': dev.idProduct,
                    'vid_hex': f"{dev.idVendor:04X}",
                    'pid_hex': f"{dev.idProduct:04X}",
                    'serial': '',
                    'manufacturer': '',
                    'product': '',
                    'model_name': DJI_PRODUCT_IDS.get(dev.idProduct, f"Unknown (PID:{dev.idProduct:#06x})"),
                    'bus': dev.bus,
                    'address': dev.address,
                    'duml_interface': None,
                    'duml_claimable': False,
                    'needs_zadig': False,
                    'interfaces': [],
                }

                # Try to read string descriptors
                try:
                    info['serial'] = dev.serial_number or ''
                except Exception:
                    pass
                try:
                    info['manufacturer'] = dev.manufacturer or ''
                except Exception:
                    pass
                try:
                    info['product'] = dev.product or ''
                except Exception:
                    pass

                # Enumerate interfaces
                try:
                    cfg = dev[0]
                    for intf in cfg:
                        intf_info = {
                            'number': intf.bInterfaceNumber,
                            'class': intf.bInterfaceClass,
                            'subclass': intf.bInterfaceSubClass,
                            'protocol': intf.bInterfaceProtocol,
                            'is_duml': (intf.bInterfaceClass == DUML_INTERFACE_CLASS and
                                        intf.bInterfaceSubClass == DUML_INTERFACE_SUBCLASS),
                            'claimable': False,
                            'ep_out': None,
                            'ep_in': None,
                        }

                        # Find bulk endpoints
                        for ep in intf:
                            if ep.bmAttributes == 2:  # Bulk transfer
                                direction = usb.util.endpoint_direction(ep.bEndpointAddress)
                                if direction == usb.util.ENDPOINT_OUT:
                                    intf_info['ep_out'] = ep.bEndpointAddress
                                elif direction == usb.util.ENDPOINT_IN:
                                    intf_info['ep_in'] = ep.bEndpointAddress

                        # Check if DUML interface
                        if intf_info['is_duml']:
                            info['duml_interface'] = intf.bInterfaceNumber

                            if probe_claim and dev.idProduct not in _open_pids:
                                # Test if we can claim it
                                try:
                                    usb.util.claim_interface(dev, intf.bInterfaceNumber)
                                    usb.util.release_interface(dev, intf.bInterfaceNumber)
                                    intf_info['claimable'] = True
                                    info['duml_claimable'] = True
                                    _claim_failed.discard(dev.idProduct)
                                except Exception:
                                    info['needs_zadig'] = True
                                    _claim_failed.add(dev.idProduct)
                            else:
                                # Not probed: repeat the last known answer
                                usable = (dev.idProduct in _open_pids
                                          or dev.idProduct not in _claim_failed)
                                intf_info['claimable'] = usable
                                info['duml_claimable'] = usable
                                info['needs_zadig'] = not usable

                        info['interfaces'].append(intf_info)
                except Exception as e:
                    logger.debug("Failed to enumerate interfaces: %s", e)

                results.append(info)

            except Exception as e:
                logger.debug("Failed to read device info: %s", e)

    except Exception as e:
        logger.error("USB scan error: %s", e)

    return results


class USBBulkTransport:
    """
    USB bulk transport for DUML communication with DJI smart controllers.
    Wraps pyusb to provide a serial-like read/write interface.
    """

    def __init__(self):
        self._dev = None
        self._ep_out = None
        self._ep_in = None
        self._intf_number = None
        self._claimed = False

    @property
    def is_open(self) -> bool:
        return self._dev is not None and self._claimed

    @property
    def pid(self) -> int | None:
        return self._dev.idProduct if self._dev else None

    @property
    def port(self) -> str:
        if self._dev:
            pid = self._dev.idProduct
            name = DJI_PRODUCT_IDS.get(pid, f"PID:{pid:#06x}")
            return f"USB:{name}"
        return ""

    def open(self, vid: int = DJI_VENDOR_ID, pid: int = None) -> None:
        """
        Open connection to a DJI USB device.

        Args:
            vid: USB vendor ID (default DJI)
            pid: USB product ID (None = find first DJI device)

        Raises:
            ConnectionError: If device not found or can't be claimed
        """
        if not PYUSB_AVAILABLE:
            raise ConnectionError(
                "USB support not available. Install: pip install pyusb libusb"
            )
        with _usb_lock:
            self._open(vid, pid)
            _open_pids.add(self._dev.idProduct)
            _claim_failed.discard(self._dev.idProduct)

    def _open(self, vid: int, pid: int | None) -> None:

        # Find the device
        if pid is not None:
            self._dev = usb.core.find(idVendor=vid, idProduct=pid, backend=_backend)
        else:
            self._dev = usb.core.find(idVendor=vid, backend=_backend)

        if self._dev is None:
            raise ConnectionError(
                "DJI RC not found via USB. Make sure it's connected via USB-C."
            )

        # Find the DUML bulk interface
        cfg = self._dev[0]
        target_intf = None
        for intf in cfg:
            if (intf.bInterfaceClass == DUML_INTERFACE_CLASS and
                    intf.bInterfaceSubClass == DUML_INTERFACE_SUBCLASS):
                target_intf = intf
                break

        if target_intf is None:
            # Fallback: try any vendor-specific interface with bulk endpoints
            for intf in cfg:
                if intf.bInterfaceClass == DUML_INTERFACE_CLASS:
                    has_bulk_out = any(
                        ep.bmAttributes == 2 and
                        usb.util.endpoint_direction(ep.bEndpointAddress) == usb.util.ENDPOINT_OUT
                        for ep in intf
                    )
                    has_bulk_in = any(
                        ep.bmAttributes == 2 and
                        usb.util.endpoint_direction(ep.bEndpointAddress) == usb.util.ENDPOINT_IN
                        for ep in intf
                    )
                    if has_bulk_out and has_bulk_in:
                        target_intf = intf
                        break

        if target_intf is None:
            raise ConnectionError("No DUML bulk interface found on this DJI device.")

        # Find bulk endpoints
        self._ep_out = usb.util.find_descriptor(
            target_intf,
            custom_match=lambda e: (
                e.bmAttributes == 2 and
                usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_OUT
            )
        )
        self._ep_in = usb.util.find_descriptor(
            target_intf,
            custom_match=lambda e: (
                e.bmAttributes == 2 and
                usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_IN
            )
        )

        if self._ep_out is None or self._ep_in is None:
            raise ConnectionError("DUML interface missing bulk endpoints.")

        self._intf_number = target_intf.bInterfaceNumber

        # Try to detach kernel driver
        try:
            if self._dev.is_kernel_driver_active(self._intf_number):
                self._dev.detach_kernel_driver(self._intf_number)
        except Exception:
            pass

        # Claim the interface
        try:
            usb.util.claim_interface(self._dev, self._intf_number)
            self._claimed = True
        except (usb.core.USBError, NotImplementedError) as e:
            _claim_failed.add(self._dev.idProduct)
            self._dev = None
            raise ConnectionError(
                f"Cannot claim USB interface {self._intf_number}.\n\n"
                f"{claim_help_text()}"
                f"\nOriginal error: {e}"
            ) from e

        # Flush any pending data. Limited, because some controllers keep sending.
        deadline = time.monotonic() + 0.5
        try:
            while time.monotonic() < deadline:
                self._ep_in.read(512, timeout=50)
        except Exception:
            pass

        logger.info(
            "USB bulk connected: VID=%04X PID=%04X intf=%d EP_OUT=%02X EP_IN=%02X",
            vid, self._dev.idProduct, self._intf_number,
            self._ep_out.bEndpointAddress, self._ep_in.bEndpointAddress
        )

    def close(self):
        """Release the USB interface and close the device."""
        if self._dev and self._claimed:
            try:
                usb.util.release_interface(self._dev, self._intf_number)
            except Exception:
                pass
            try:
                usb.util.dispose_resources(self._dev)
            except Exception:
                pass
            _open_pids.discard(self._dev.idProduct)     # only now is it free
        self._dev = None
        self._ep_out = None
        self._ep_in = None
        self._claimed = False

    def write(self, data: bytes) -> int:
        """Write data to the USB bulk OUT endpoint."""
        if not self.is_open:
            raise ConnectionError("USB device not open")
        try:
            return self._ep_out.write(data, timeout=1000)
        except usb.core.USBError as e:
            raise OSError(f"USB write error: {e}") from e

    def read(self, size: int = 512, timeout: int = 500) -> bytes | None:
        """
        Read data from the USB bulk IN endpoint.
        Returns bytes or None on timeout.
        """
        if not self.is_open:
            raise ConnectionError("USB device not open")
        try:
            data = self._ep_in.read(size, timeout=timeout)
            return bytes(data)
        except usb.core.USBTimeoutError:
            return None
        except usb.core.USBError as e:
            raise OSError(f"USB read error: {e}") from e
