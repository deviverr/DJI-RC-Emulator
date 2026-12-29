"""
DJI RC connection manager — supports serial (RC-N1) and USB bulk (RM330, RC 2).
Handles device detection, connection, DUML communication,
and auto-reconnect on USB disconnect.
"""
import re
import time
import logging
from threading import Thread, Event

import serial
import serial.tools.list_ports

from src import controllers
from src.duml import (
    build_enable_simulator, build_read_sticks, read_packet,
    extract_packet_from_bytes, extract_all_packets_from_bytes,
    parse_stick_data, STICK_RESPONSE_LENGTHS,
    build_read_raw_sticks, build_read_calibration,
    parse_raw_sticks, parse_calibration, raw_channels_to_sticks,
)
from src.usb_transport import (
    USBBulkTransport, scan_dji_usb_devices, is_usb_available,
    DJI_PRODUCT_IDS, DJI_VENDOR_ID,
)
from src.adb_transport import (
    ADBJoystickTransport, scan_adb_devices, is_adb_available, UNAUTHORIZED_HELP,
)

logger = logging.getLogger(__name__)

# Strings to search for in USB serial port descriptions
PORT_IDENTIFIERS = ["For Protocol", "RM330", "DJI"]

# USB product IDs whose raw ADC register is known to be live, with the channel
# order and polarity in duml.py: the DJI RC (RM330).
RAW_STICK_PIDS = {0x1023}

# How often the last ADB frame is repeated while the controller sends nothing
ADB_REPEAT_INTERVAL = 0.01


def find_dji_port() -> str | None:
    """
    Scan serial ports for a DJI RC controller.
    Returns the port name (e.g. 'COM5') or None if not found.
    """
    ports = serial.tools.list_ports.comports(include_links=True)
    for port in ports:
        desc = (port.description or "").lower()
        mfr = (port.manufacturer or "").lower()
        hwid = (port.hwid or "").lower()
        combined = f"{desc} {mfr} {hwid}"
        for identifier in PORT_IDENTIFIERS:
            if identifier.lower() in combined:
                if "for protocol" in desc:
                    logger.info("Found DJI RC on %s: %s", port.device, port.description)
                    return port.device
    # Second pass: accept any DJI-related port
    for port in ports:
        desc = (port.description or "").lower()
        mfr = (port.manufacturer or "").lower()
        hwid = (port.hwid or "").lower()
        combined = f"{desc} {mfr} {hwid}"
        for identifier in PORT_IDENTIFIERS:
            if identifier.lower() in combined:
                logger.info("Found DJI device on %s: %s", port.device, port.description)
                return port.device
    return None


def serial_model(port) -> str:
    """The controller behind a serial port, "" when it does not say."""
    description = port.description or ""
    if port.vid == DJI_VENDOR_ID and controllers.identify(DJI_PRODUCT_IDS.get(port.pid, "")):
        return DJI_PRODUCT_IDS[port.pid]
    if controllers.identify(description):
        return re.sub(r'\s*\(COM\d+\)$', '', description)
    # The controllers with a screen are read over ADB or USB, so a DJI port that
    # only says "For Protocol" is an RC-N1 or one of its successors.
    return "DJI RC-N1" if "for protocol" in description.lower() else ""


def list_all_ports() -> list[dict]:
    """Return list of all serial ports with details, for the GUI port selector."""
    result = []
    for port in serial.tools.list_ports.comports(include_links=True):
        result.append({
            'device': port.device,
            'description': port.description or '',
            'manufacturer': port.manufacturer or '',
            'hwid': port.hwid or '',
        })
    return result


def scan_all_devices(probe_claim: bool = True) -> list[dict]:
    """
    Scan for all DJI devices — both serial ports and USB bulk devices.
    Returns unified list with 'type' field ('serial' or 'usb').

    probe_claim is forwarded to scan_dji_usb_devices; pass False for cheap
    periodic refreshes that must not disturb an interface in use.
    """
    devices = []

    # ADB joystick devices. Listed first because on smart controllers this is
    # the only transport that delivers stick data in real time — the DUML
    # register behind the USB bulk interface refreshes at about 1 Hz.
    if is_adb_available():
        for dev in scan_adb_devices(include_unauthorized=True):
            model = dev['model'].replace('_', ' ') or dev['product'] or 'DJI Controller'
            authorized = dev['state'] == 'device'
            devices.append({
                'type': 'adb',
                'device': f"ADB:{dev['serial']}",
                'description': (f"{model} (real-time)" if authorized
                                else f"{model} — authorise USB debugging"),
                'serial': dev['serial'],
                'serial_short': dev['serial'][:10] + ('...' if len(dev['serial']) > 10 else ''),
                'model': model,
                'authorized': authorized,
                'needs_auth': not authorized,
                'is_dji': True,
            })

    # Serial ports
    for port in serial.tools.list_ports.comports(include_links=True):
        devices.append({
            'type': 'serial',
            'device': port.device,
            'description': port.description or '',
            'manufacturer': port.manufacturer or '',
            'hwid': port.hwid or '',
            'model': serial_model(port),
            'is_dji': any(
                ident.lower() in f"{(port.description or '')} {(port.manufacturer or '')} {(port.hwid or '')}".lower()
                for ident in PORT_IDENTIFIERS
            ),
        })

    # USB bulk devices
    if is_usb_available():
        for usb_dev in scan_dji_usb_devices(probe_claim=probe_claim):
            sn = usb_dev.get('serial', '')
            sn_short = sn[:10] + '...' if len(sn) > 10 else sn
            devices.append({
                'type': 'usb',
                'device': f"USB:{usb_dev['pid_hex']}",
                'description': usb_dev['model_name'],
                'serial': sn,
                'serial_short': sn_short,
                'pid': usb_dev['pid'],
                'needs_zadig': usb_dev.get('needs_zadig', False),
                'duml_claimable': usb_dev.get('duml_claimable', False),
                'is_dji': True,
            })

    return devices


class RCConnection:
    """
    Manages connection to a DJI RC controller via serial or USB bulk.
    Runs a background thread that:
      1. Connects to the RC (auto-detect or specified device)
      2. Enables simulator mode for fast stick updates
      3. Continuously polls stick/button values
      4. Auto-reconnects on disconnect

    Callbacks:
      on_stick_data(data: dict) - called with parsed stick values
      on_connection_changed(connected: bool, port: str) - called on connect/disconnect
      on_raw_packet(packet: bytes) - called with every raw response (for debug view)
      on_error(message: str) - called on errors
    """

    def __init__(self):
        self._serial: serial.Serial | None = None
        self._usb: USBBulkTransport | None = None
        self._adb: ADBJoystickTransport | None = None
        self._active_transport: str = ""  # "serial", "usb" or "adb"
        self._thread: Thread | None = None
        self._leaving: Thread | None = None     # told to stop, but still busy
        self._stop_event = Event()              # of the thread that is at work
        self._stop_newest = self._stop_event    # of the thread started last
        self._device_override: dict | None = None  # {"type": "serial"/"usb", ...}
        self._poll_interval: float = 0.005
        self._reconnect_interval: float = 2.0
        self._connected = False

        # Packet format override: None (auto), "38-byte", or "32-byte"
        self._format_override: str | None = None

        # Raw-ADC fast path (cmd_id 0xF5). Selected per device at connect time.
        self._use_raw_sticks = False
        self._calibration: list[tuple[int, int, int] | None] | None = None
        self._last_buttons: dict = {}

        # Stats tracking
        self._packet_count = 0
        self._packets_per_sec = 0.0
        self._last_stats_time = 0.0
        self._last_stats_count = 0
        self._connect_time = 0.0
        self._model_name = ""

        # Callbacks
        self.on_stick_data = None
        self.on_connection_changed = None
        self.on_raw_packet = None
        self._last_error = ""
        self.on_error = None

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def port_name(self) -> str:
        if self._active_transport == "serial" and self._serial and self._serial.is_open:
            return self._serial.port
        if self._active_transport == "usb" and self._usb and self._usb.is_open:
            return self._usb.port
        if self._active_transport == "adb" and self._adb and self._adb.is_open:
            return self._adb.port
        return ""

    @property
    def packets_per_sec(self) -> float:
        return self._packets_per_sec

    @property
    def connect_elapsed(self) -> float:
        if self._connected and self._connect_time > 0:
            return time.time() - self._connect_time
        return 0.0

    @property
    def transport(self) -> str:
        """How the controller is read: adb, usb or serial."""
        return self._active_transport

    @property
    def model_name(self) -> str:
        return self._model_name

    def set_device_override(self, device_info: dict | None):
        """
        Set a specific device to use instead of auto-detection.
        device_info: {"type": "serial", "port": "COM5"}
                  or {"type": "usb", "pid": 0x1023}
                  or None for auto-detect
        """
        self._device_override = device_info

    def set_port_override(self, port: str | None):
        """Legacy: set a specific COM port. Use set_device_override for USB."""
        if port:
            self._device_override = {"type": "serial", "port": port}
        else:
            self._device_override = None

    def set_poll_interval(self, interval_ms: float):
        """Set polling interval in milliseconds (minimum 1ms)."""
        self._poll_interval = max(0.001, interval_ms / 1000.0)

    def set_format_override(self, override: str | None):
        """Force packet format: '38-byte', '32-byte', or None for auto."""
        self._format_override = override

    def set_reconnect_interval(self, seconds: float):
        """Set reconnect delay in seconds."""
        self._reconnect_interval = max(0.5, seconds)

    def start(self):
        """Start the connection thread."""
        if self._thread and self._thread.is_alive():
            return
        self._stop_newest = Event()
        self._thread = Thread(target=self._run, args=(self._stop_newest, self._leaving),
                              daemon=True, name="RCConnection")
        self._leaving = None
        self._thread.start()

    def stop(self):
        """Stop the connection thread and close transport."""
        self._stop_newest.set()
        thread, self._thread = self._thread, None
        if thread:
            # While it only searches there is nothing to let go of, and adb can
            # take seconds to answer: do not make the window wait for that.
            thread.join(timeout=3.0 if self._connected else 0.3)
            if thread.is_alive():
                self._leaving = thread
                if not self._connected:
                    return              # it closes whatever it is opening
        self._close_transport()

    def _close_transport(self):
        if self._serial:
            try:
                self._serial.close()
            except Exception:
                pass
            self._serial = None
        if self._usb:
            try:
                self._usb.close()
            except Exception:
                pass
            self._usb = None
        if self._adb:
            try:
                self._adb.close()
            except Exception:
                pass
            self._adb = None
        self._active_transport = ""
        if self._connected:
            self._connected = False
            self._model_name = ""
            self._packets_per_sec = 0.0
            self._fire_connection_changed(False, "")

    def _fire_connection_changed(self, connected: bool, port: str):
        self._last_error = ""
        logger.info("Connected: %s", port) if connected else logger.info("Disconnected")
        if self.on_connection_changed:
            try:
                self.on_connection_changed(connected, port)
            except Exception:
                pass

    def _fire_stick_data(self, data: dict):
        self._packet_count += 1
        self._update_stats()
        if self.on_stick_data:
            try:
                self.on_stick_data(data)
            except Exception:
                pass

    def _repeat_stick_data(self, data: dict):
        """Like _fire_stick_data, but not counted as a packet."""
        if self.on_stick_data:
            try:
                self.on_stick_data(data)
            except Exception:
                pass

    def _fire_raw_packet(self, packet: bytes):
        if self.on_raw_packet:
            try:
                self.on_raw_packet(packet)
            except Exception:
                pass

    def _fire_error(self, msg: str):
        if self._stop_event.is_set():
            return                      # nobody waits for this connection any more
        if msg != self._last_error:     # retries would fill the log with it
            logger.error(msg)
            self._last_error = msg
        if self.on_error:
            try:
                self.on_error(msg)
            except Exception:
                pass

    def _update_stats(self):
        """Update packets-per-second calculation."""
        now = time.time()
        elapsed = now - self._last_stats_time
        if elapsed >= 1.0:
            count_diff = self._packet_count - self._last_stats_count
            self._packets_per_sec = count_diff / elapsed
            self._last_stats_time = now
            self._last_stats_count = self._packet_count

    def _connect(self) -> bool:
        """Attempt to connect to the DJI RC via serial or USB."""
        override = self._device_override

        if override:
            if override.get('type') == 'adb':
                return self._connect_adb(serial=override.get('serial'))
            elif override.get('type') == 'usb':
                return self._connect_usb(pid=override.get('pid'))
            elif override.get('type') == 'serial':
                return self._connect_serial(port=override.get('port'))

        # Auto-detect. ADB first: on smart controllers it is the only transport
        # that reports stick movement in real time.
        if is_adb_available():
            if scan_adb_devices():
                if self._connect_adb(serial=None):
                    return True
            elif scan_adb_devices(include_unauthorized=True):
                # Do not drop to the 1 Hz DUML path without saying why.
                self._fire_error(UNAUTHORIZED_HELP)

        serial_port = find_dji_port()
        if serial_port:
            return self._connect_serial(port=serial_port)

        # Try USB bulk
        if is_usb_available():
            usb_devices = scan_dji_usb_devices()
            for dev in usb_devices:
                if dev.get('duml_claimable'):
                    return self._connect_usb(pid=dev['pid'])
                elif dev.get('needs_zadig'):
                    self._fire_error(
                        "DJI RC found via USB but needs WinUSB driver. "
                        "Use Zadig to install WinUSB on the BULK interface."
                    )
                    return False

        return False

    def _connect_serial(self, port: str) -> bool:
        """Connect via serial port."""
        try:
            found = next((serial_model(p) for p in serial.tools.list_ports.comports(
                include_links=True) if p.device == port), "")
            self._serial = serial.Serial(
                port=port,
                baudrate=115200,
                timeout=0.1,
                write_timeout=1.0,
            )
            logger.info("Opened serial port: %s", port)

            enable_pkt = build_enable_simulator()
            self._serial.write(enable_pkt)
            time.sleep(0.05)
            self._serial.reset_input_buffer()
            if self._stop_event.is_set():
                self._close_transport()
                return False

            self._active_transport = "serial"
            self._connected = True
            self._connect_time = time.time()
            self._last_stats_time = self._connect_time
            self._last_stats_count = 0
            self._packet_count = 0
            self._model_name = found or f"Serial ({port})"
            self._fire_connection_changed(True, port)
            return True

        except (serial.SerialException, OSError) as e:
            self._fire_error(f"Could not open {port}: {e}")
            self._close_transport()
            return False

    def _connect_usb(self, pid: int | None = None) -> bool:
        """Connect via USB bulk transport."""
        try:
            self._usb = USBBulkTransport()
            self._usb.open(pid=pid)
            logger.info("Opened USB device: %s", self._usb.port)

            enable_pkt = build_enable_simulator()
            self._usb.write(enable_pkt)
            time.sleep(0.1)
            # Read enable response (don't discard — log for diagnostics)
            try:
                resp = self._usb.read(512, timeout=200)
                if resp:
                    logger.info("Enable-sim response (%d bytes): %s", len(resp), resp.hex())
            except Exception:
                pass

            self._last_buttons = {}   # nothing is held on a fresh connection
            self._use_raw_sticks = self._probe_raw_sticks()
            if self._use_raw_sticks:
                self._read_calibration()
            if self._stop_event.is_set():
                self._close_transport()
                return False

            self._active_transport = "usb"
            self._connected = True
            self._connect_time = time.time()
            self._last_stats_time = self._connect_time
            self._last_stats_count = 0
            self._packet_count = 0
            # Resolve model name from PID
            if pid and pid in DJI_PRODUCT_IDS:
                self._model_name = DJI_PRODUCT_IDS[pid]
            else:
                self._model_name = self._usb.port
            self._fire_connection_changed(True, self._usb.port)
            return True

        except ConnectionError as e:
            self._fire_error(str(e))
            self._usb.close()
            self._usb = None
            return False
        except Exception as e:
            self._fire_error(f"USB connection error: {e}")
            self._usb.close()
            self._usb = None
            return False

    def _connect_adb(self, serial: str | None = None) -> bool:
        """Connect to the controller's joystick node over ADB."""
        try:
            self._adb = ADBJoystickTransport()
            self._adb.on_data = self._fire_stick_data
            self._adb.on_error = self._fire_error
            self._adb.open(serial=serial)
            if self._stop_event.is_set():
                self._close_transport()
                return False

            self._active_transport = "adb"
            self._connected = True
            self._connect_time = time.time()
            self._last_stats_time = self._connect_time
            self._last_stats_count = 0
            self._packet_count = 0
            self._model_name = self._adb.model_name
            self._fire_connection_changed(True, self._adb.port)
            return True

        except ConnectionError as e:
            self._fire_error(str(e))
            self._close_transport()
            return False
        except Exception as e:
            self._fire_error(f"ADB connection error: {e}")
            self._close_transport()
            return False

    def _wait_loop_adb(self):
        """
        ADB transport is event-driven: the reader thread fires on_data itself,
        so this repeats the last frame in between and watches for the stream dying.
        """
        while not self._stop_event.is_set():
            if not self._adb or not self._adb.is_open:
                raise OSError("ADB joystick stream stopped")
            self._adb.repeat_last_frame(self._repeat_stick_data)
            self._stop_event.wait(ADB_REPEAT_INTERVAL)

    def _read_calibration(self):
        """Fetch per-channel stick calibration so raw ADC counts can be scaled."""
        self._calibration = None
        deadline = time.time() + 0.5
        while time.time() < deadline:
            try:
                self._usb.write(build_read_calibration())
                raw = self._usb.read(512, timeout=50)
            except Exception:
                return
            if not raw:
                continue
            for packet in extract_all_packets_from_bytes(raw):
                calibration = parse_calibration(packet)
                if calibration:
                    self._calibration = calibration
                    logger.info("Stick calibration: %s", calibration)
                    return
        logger.info("No stick calibration available — using default ADC scaling")

    def _probe_raw_sticks(self) -> bool:
        """
        Decide whether to read the raw-ADC register instead of the scaled one.

        Only for controllers it was measured on: the channel order and the
        inverted left stick are wiring details that other models need not share.
        """
        if self._usb.pid not in RAW_STICK_PIDS:
            logger.info("Using scaled stick register (0x01)")
            return False
        deadline = time.time() + 0.6
        while time.time() < deadline:
            try:
                self._usb.write(build_read_raw_sticks())
                raw = self._usb.read(512, timeout=20)
            except Exception:
                break
            if raw and any(parse_raw_sticks(p) for p in extract_all_packets_from_bytes(raw)):
                logger.info("Using raw ADC stick register (0xF5) — real-time source")
                return True
        logger.info("Raw stick register did not answer — using scaled register (0x01)")
        return False

    def _run(self, stop: Event, previous: Thread | None = None):
        """Main connection loop: connect, poll, reconnect on failure."""
        if previous:
            previous.join()     # both would use the same transports
        self._stop_event = stop
        while not self._stop_event.is_set():
            if not self._connected:
                if not self._connect():
                    self._stop_event.wait(self._reconnect_interval)
                    continue

            try:
                if self._active_transport == "serial":
                    self._poll_loop_serial()
                elif self._active_transport == "usb":
                    self._poll_loop_usb()
                elif self._active_transport == "adb":
                    self._wait_loop_adb()
            except (serial.SerialException, OSError) as e:
                self._fire_error(f"Connection lost: {e}")
            except Exception as e:
                self._fire_error(f"Unexpected error: {e}")

            self._close_transport()
            if not self._stop_event.is_set():
                self._stop_event.wait(self._reconnect_interval)

        # stop() does not wait for a slow connection attempt. If it succeeded
        # after that, nobody else would close it.
        self._close_transport()

    def _try_parse_stick(self, packet: bytes) -> dict | None:
        """Parse stick data, respecting format override."""
        if self._format_override:
            return parse_stick_data(packet, format_override=self._format_override)
        if len(packet) in STICK_RESPONSE_LENGTHS:
            return parse_stick_data(packet)
        return None

    def _poll_loop_serial(self):
        """Poll stick data over serial."""
        consecutive_errors = 0
        max_consecutive_errors = 20

        while not self._stop_event.is_set():
            try:
                request = build_read_sticks()
                self._serial.write(request)

                packet = read_packet(self._serial)
                if packet is None:
                    consecutive_errors += 1
                    if consecutive_errors >= max_consecutive_errors:
                        raise serial.SerialException("Too many consecutive read failures")
                    continue

                consecutive_errors = 0
                self._fire_raw_packet(packet)

                data = self._try_parse_stick(packet)
                if data:
                    self._fire_stick_data(data)

                time.sleep(self._poll_interval)

            except (serial.SerialException, OSError):
                raise

    def _poll_loop_usb(self):
        """Poll stick data over USB bulk — adaptive passive/active approach.

        Some DJI smart controllers (RM330, RC 2) push stick data
        automatically after enable_simulator, while simpler RCs need
        explicit read_sticks requests.  This loop tries passive
        listening first, then falls back to active polling.
        """
        consecutive_timeouts = 0
        max_consecutive_timeouts = 100
        last_enable_time = time.time()
        enable_interval = 3.0
        last_button_poll = 0.0
        button_interval = 0.2
        use_active_poll = True   # RM330/RC2 need explicit read_sticks requests
        passive_timeout_count = 0
        max_passive_tries = 5   # brief passive check before active fallback
        total_packets = 0
        total_stick_packets = 0
        logged_first_data = False

        logger.info("USB poll: starting in active mode")

        while not self._stop_event.is_set():
            try:
                now = time.time()

                # Re-send enable_simulator periodically
                if now - last_enable_time >= enable_interval:
                    try:
                        self._usb.write(build_enable_simulator())
                        last_enable_time = now
                    except Exception as e:
                        logger.debug("Re-send enable_simulator failed: %s", e)

                # In active mode, explicitly request stick data
                if use_active_poll:
                    if self._use_raw_sticks:
                        self._usb.write(build_read_raw_sticks())
                        # The raw register carries no button state, so fold in a
                        # slower query for the scaled packet that does.
                        if now - last_button_poll >= button_interval:
                            last_button_poll = now
                            self._usb.write(build_read_sticks())
                    else:
                        self._usb.write(build_read_sticks())

                # Read — minimal timeout for lowest latency
                raw = self._usb.read(512, timeout=10)

                if raw is None or len(raw) == 0:
                    consecutive_timeouts += 1

                    if not use_active_poll:
                        passive_timeout_count += 1
                        if passive_timeout_count >= max_passive_tries:
                            use_active_poll = True
                            logger.info(
                                "No data in passive mode after %d reads "
                                "— switching to active DUML polling",
                                passive_timeout_count,
                            )

                    if consecutive_timeouts >= max_consecutive_timeouts:
                        raise OSError(
                            "No data from DJI RC after %d reads (%s mode)"
                            % (
                                max_consecutive_timeouts,
                                "active" if use_active_poll else "passive",
                            )
                        )
                    continue

                consecutive_timeouts = 0

                # Diagnostic: log first data received
                if not logged_first_data:
                    logged_first_data = True
                    logger.info(
                        "First USB data (%s mode, %d bytes): %s",
                        "active" if use_active_poll else "passive",
                        len(raw),
                        raw[:64].hex(),
                    )

                # Extract ALL DUML packets from the bulk read
                packets = extract_all_packets_from_bytes(raw)

                if not packets:
                    if total_packets < 10:
                        logger.info(
                            "USB data (%d bytes) — no valid DUML packets: %s",
                            len(raw),
                            raw[:64].hex(),
                        )
                    continue

                for packet in packets:
                    total_packets += 1
                    self._fire_raw_packet(packet)

                    if self._use_raw_sticks:
                        counts = parse_raw_sticks(packet)
                        if counts:
                            total_stick_packets += 1
                            if total_stick_packets == 1:
                                logger.info("Receiving stick data from RC (raw ADC)")
                            frame = raw_channels_to_sticks(counts, self._calibration)
                            frame.update(self._last_buttons)
                            self._fire_stick_data(frame)
                            continue

                    data = self._try_parse_stick(packet)
                    if data and self._use_raw_sticks:
                        # Scaled packet in raw mode: keep only the button state
                        self._last_buttons = {
                            key: data[key] for key in
                            ('photo', 'video', 'btn_raw')
                            if key in data
                        }
                        continue

                    if data:
                        total_stick_packets += 1
                        if total_stick_packets == 1:
                            logger.info("Receiving stick data from RC")
                        self._fire_stick_data(data)
                    elif total_packets <= 20:
                        # Log non-stick packets for diagnostics
                        cmd_s = packet[9] if len(packet) > 9 else 0xFF
                        cmd_i = packet[10] if len(packet) > 10 else 0xFF
                        logger.info(
                            "DUML pkt #%d: len=%d cmd_set=0x%02X "
                            "cmd_id=0x%02X data=%s",
                            total_packets,
                            len(packet),
                            cmd_s,
                            cmd_i,
                            packet.hex(),
                        )

                # No sleep — USB read timeout provides pacing

            except (OSError, ConnectionError):
                raise
