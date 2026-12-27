"""The application and its main window, without a controller or a driver."""
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication  # noqa: E402

import main  # noqa: E402
from src import gamepad, usb_transport  # noqa: E402
from src.adb_transport import UNAUTHORIZED_HELP  # noqa: E402
from src.config_manager import ConfigManager  # noqa: E402
from src.gui import main_window  # noqa: E402
from src.rc_connection import RCConnection  # noqa: E402
from tests.test_input_and_gamepad import raw  # noqa: E402

FULL = raw(left_v=1684) | {'photo': True}


class LinkLoss(unittest.TestCase):
    def test_gamepad_is_released(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(main, 'ConfigManager',
                                  lambda: ConfigManager(os.path.join(folder, 'c.json'))), \
                mock.patch.object(gamepad, 'BACKEND', 'machid'):
            app = main.Application()
            app.input_proc.smoothing['left_v'] = 0.5
            app.gamepad._gamepad, app.gamepad._initialized = mock.Mock(), True
            send = app.gamepad._gamepad.send
            app._on_stick_data(FULL)
            self.assertEqual(send.call_args.args, (0, -32767, 0, 0, 0, 0, 1))
            app._on_connection_changed(False, '')
            self.assertEqual(send.call_args.args, (0,) * 7)
            app._on_stick_data(raw())       # smoothing does not remember full stick
            self.assertEqual(send.call_args.args, (0,) * 7)


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self, scan=lambda probe_claim: []):
        patch = mock.patch.object(main_window, 'scan_all_devices', scan)
        patch.start()
        self.addCleanup(patch.stop)
        window = main_window.MainWindow()
        window.show()
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        return window

    def wait_for(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline, 'timed out')
            self.app.processEvents()
            time.sleep(0.002)

    def test_slow_scan_does_not_block_the_window(self):
        release, probes = threading.Event(), []
        gui_thread = threading.get_ident()

        def scan(probe_claim):
            self.assertNotEqual(threading.get_ident(), gui_thread)
            probes.append(probe_claim)
            release.wait(10)
            return [{'type': 'serial', 'device': 'COM9', 'description': 'test'}]

        window = self.window(scan)
        window._auto_refresh_ports()            # skipped, one is running
        window._scan_btn.click()                # kept for afterwards
        self.assertEqual(window._port_combo.count(), 1)
        release.set()
        self.wait_for(lambda: probes == [True, True] and not window._scan_running)
        self.assertEqual(window._port_combo.count(), 2)

    def test_list_does_not_change_while_it_is_open(self):
        window = self.window()
        self.wait_for(lambda: not window._scan_running)
        window._port_combo.showPopup()
        window._on_devices_scanned(
            [{'type': 'serial', 'device': 'COM9', 'description': 'test'}], True)
        self.assertEqual(window._port_combo.count(), 1)
        window._port_combo.hidePopup()
        self.wait_for(lambda: window._port_combo.count() == 2)

    def test_display_follows_and_centres_after_disconnect(self):
        window = self.window()
        sample = main.InputProcessor().process(FULL)
        window._update_connection(True, 'COM9')
        window._queue_stick_data(sample)
        window._render_pending_stick_data()
        self.assertEqual(window._value_labels['ly_val'].text().strip(), '+32767')
        window._queue_stick_data(sample)
        window._update_connection(False, '')
        window._queue_stick_data(sample)        # was still in the event queue
        window._render_pending_stick_data()
        self.assertEqual(window._value_labels['ly_val'].text().strip(), '+0')
        self.assertFalse(window._led_indicators['photo']._active)

    def test_long_message_does_not_change_the_layout(self):
        window = self.window()
        self.app.processEvents()
        before = window.minimumSizeHint(), window.statusBar().height()
        window._show_error(UNAUTHORIZED_HELP)
        self.app.processEvents()
        self.assertEqual((window.minimumSizeHint(), window.statusBar().height()), before)
        self.assertEqual(window._statusbar_label.toolTip(), UNAUTHORIZED_HELP)


@unittest.skipUnless(usb_transport.PYUSB_AVAILABLE, 'needs pyusb and libusb')
class UsbScan(unittest.TestCase):
    def setUp(self):
        endpoints = [mock.Mock(bmAttributes=2, bEndpointAddress=a) for a in (0x01, 0x81)]
        interface = mock.MagicMock(bInterfaceNumber=1, bInterfaceClass=0xFF,
                                   bInterfaceSubClass=0x43, bInterfaceProtocol=1)
        interface.__iter__.side_effect = lambda: iter(endpoints)
        device = mock.MagicMock(idVendor=0x2CA3, idProduct=0x1023, serial_number='',
                                manufacturer='', product='', bus=1, address=2)
        device.__getitem__.return_value = [interface]
        self.endpoint_in = endpoints[1]
        self.endpoint_in.read.side_effect = usb_transport.usb.core.USBError('empty')
        util = usb_transport.usb.util
        self.claim = mock.Mock()
        for patch in (
                mock.patch.object(usb_transport.usb.core, 'find', side_effect=lambda **k:
                                  [device] if k.get('find_all') else device),
                mock.patch.object(util, 'find_descriptor', side_effect=lambda intf, custom_match:
                                  next(e for e in endpoints if custom_match(e))),
                mock.patch.object(util, 'claim_interface', self.claim),
                mock.patch.object(util, 'release_interface'),
                mock.patch.object(util, 'dispose_resources')):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(usb_transport._claim_failed.clear)
        self.addCleanup(usb_transport._open_pids.clear)

    def scan(self, probe):
        found, = usb_transport.scan_dji_usb_devices(probe_claim=probe)
        return found['needs_zadig'], found['duml_claimable']

    def test_quick_scan_remembers_the_missing_driver(self):
        self.assertEqual(self.scan(False), (False, True))     # nothing known yet
        self.claim.side_effect = OSError
        self.assertEqual(self.scan(True), (True, False))
        self.assertEqual(self.scan(False), (True, False))     # still known
        self.claim.side_effect = None                         # driver installed
        self.assertEqual(self.scan(True), (False, True))
        self.assertEqual(self.scan(False), (False, True))

    def test_failed_connect_is_remembered_too(self):
        self.claim.side_effect = usb_transport.usb.core.USBError('no driver')
        with self.assertRaisesRegex(ConnectionError, 'Cannot claim'):
            usb_transport.USBBulkTransport().open(pid=0x1023)
        self.assertEqual(self.scan(False), (True, False))

    def test_scan_leaves_an_open_connection_alone(self):
        transport = usb_transport.USBBulkTransport()
        transport.open(pid=0x1023)
        self.claim.reset_mock()
        self.assertEqual(self.scan(True), (False, True))
        self.claim.assert_not_called()
        transport.close()
        self.scan(True)
        self.claim.assert_called_once()

    def test_controller_that_keeps_sending_can_be_opened(self):
        self.endpoint_in.read.side_effect = lambda *_, **__: time.sleep(0.01) or b'x'
        start = time.monotonic()
        usb_transport.USBBulkTransport().open(pid=0x1023)
        self.assertLess(time.monotonic() - start, 3)

    def test_failed_first_write_frees_the_interface(self):
        connection = RCConnection()
        with mock.patch.object(usb_transport.USBBulkTransport, 'write', side_effect=OSError):
            self.assertFalse(connection._connect_usb(0x1023))
        self.assertEqual(usb_transport._open_pids, set())


if __name__ == '__main__':
    unittest.main()
