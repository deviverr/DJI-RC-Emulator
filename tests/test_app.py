"""The application and its main window, without a controller or a driver."""
import logging
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import main  # noqa: E402
from src import app_log, gamepad, usb_transport  # noqa: E402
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
        # Really delete it: its timer would go on scanning during the next tests
        self.addCleanup(QApplication.sendPostedEvents, window, QEvent.Type.DeferredDelete)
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
        self.assertEqual(window._view.screen.bars.values['gamepad_left_y'], 1.0)
        self.assertEqual(window._view._sample['stick_input']['left_v'], 1.0)
        self.assertEqual(window._view.screen.pressed.text(), 'Photo button: A')
        window._queue_stick_data(sample)
        window._update_connection(False, '')
        window._queue_stick_data(sample)        # was still in the event queue
        window._render_pending_stick_data()
        self.assertEqual(set(window._view.screen.bars.values.values()), {0.0})
        self.assertFalse(window._view._sample)
        self.assertEqual(window._view.screen.pressed.text(), '')

    def test_long_message_does_not_change_the_layout(self):
        window = self.window()
        window.set_connecting(True)
        self.app.processEvents()
        before = window.minimumSizeHint(), window._view.screen.geometry()
        window._show_error(UNAUTHORIZED_HELP)
        self.app.processEvents()
        self.assertEqual((window.minimumSizeHint(), window._view.screen.geometry()), before)
        self.assertEqual(window._view.screen.detail.text(), UNAUTHORIZED_HELP.splitlines()[0])
        self.assertEqual(window._view.screen.detail.toolTip(), UNAUTHORIZED_HELP)

    def test_says_what_is_missing(self):
        window = self.window()
        self.wait_for(lambda: not window._scan_running)
        rows = lambda: [row.title.text() for row in window._view.screen.rows]  # noqa: E731
        window.set_gamepad_state('missing')
        window._show_devices([{'type': 'usb', 'description': 'DJI RC', 'pid': 0x1023,
                               'needs_zadig': True}])
        self.assertEqual(rows(), ['Let this computer read the sticks', 'Install the virtual gamepad'])
        window._update_connection(True, 'USB:DJI RC')
        self.assertEqual(rows(), ['Install the virtual gamepad'])
        window.set_gamepad_state('ready')
        self.assertEqual(rows(), [])
        self.assertEqual(window._view.screen.title.text(), 'Ready to play')

    def test_allowed_debugging_connects_again_with_the_buttons(self):
        window = self.window()
        self.wait_for(lambda: not window._scan_running)
        window.on_connect_clicked, window.on_disconnect_clicked = mock.Mock(), mock.Mock()
        adb = {'type': 'adb', 'description': 'DJI RC', 'serial': '1'}
        window._show_devices([adb | {'needs_auth': True}])
        window._update_connection(True, 'USB:DJI RC')
        self.assertTrue(window._scan_btn.isVisible())
        window._show_devices([adb])
        window.on_disconnect_clicked.assert_called_once_with()
        window.on_connect_clicked.assert_called_once_with(None)
        window._show_devices([adb | {'needs_auth': True}])
        window._update_connection(True, 'ADB:DJI RC')
        self.assertFalse(window._view.screen.rows)

    def test_debugging_is_asked_for_only_where_it_helps(self):
        window = self.window()
        self.wait_for(lambda: not window._scan_running)
        window._show_devices([{'type': 'adb', 'description': 'x', 'serial': '1', 'needs_auth': True}])
        for kind, title in (('rc', None), ('rc2', "Get faster sticks"),
                            ('rc_pro', "Let this computer read the buttons")):
            window._set_controller(kind, 'usb')
            window._update_connection(True, 'USB:x')
            window._problem = 'adb_auth'
            self.assertEqual([row[0] for row in window._problems() if 'debugging' in row[1]],
                             [title] if title else [])

    def test_device_chosen_while_searching_is_used(self):
        window = self.window()
        self.wait_for(lambda: not window._scan_running)
        window.on_connect_clicked = mock.Mock()
        window._show_devices([{'type': 'serial', 'device': 'COM9', 'description': 'test'}])
        window.set_connecting(True)
        window._port_combo.setCurrentIndex(1)
        window._port_combo.activated.emit(1)
        window.on_connect_clicked.assert_called_once_with({'type': 'serial', 'port': 'COM9'})

    def test_window_fits_on_the_screen(self):
        window = self.window()
        window.setMinimumSize(1, 1)
        window.restore_window_geometry({'width': 5000, 'height': 5000, 'x': None, 'y': None})
        room = window.screen().availableGeometry()
        self.assertLess(window.height(), room.height())
        self.assertLess(window.width(), room.width())

    def test_active_profile_stays_checked(self):
        window = self.window()
        window._profile_menu.actions()[0].trigger()
        window._profile_menu.aboutToShow.emit()
        self.assertTrue(window._profile_menu.actions()[0].isChecked())

    def test_buttons_follow_the_connection(self):
        window = self.window()
        shown = lambda: [b.text() for b in (window._connect_btn, window._disconnect_btn)  # noqa: E731
                         if b.isVisible()]
        self.assertEqual(shown(), ['Connect'])
        window.set_connecting(True)
        self.assertEqual(shown(), ['Stop'])
        window._update_connection(True, 'COM9')
        self.assertEqual(shown(), ['Disconnect'])
        window._update_connection(False, '')    # cable pulled: the app keeps trying
        self.assertEqual(shown(), ['Stop'])
        window._update_connection(True, 'COM9')
        window._disconnect_btn.click()
        window._update_connection(False, '')    # comes late from the other thread
        self.assertEqual(shown(), ['Connect'])

    def test_click_on_a_control_opens_its_settings(self):
        window = self.window()
        window._set_controller('rc_pro', 'adb')     # has every control
        for control, (page, _) in main_window.CONTROL_PAGES.items():
            QTest.mouseClick(window._view, Qt.MouseButton.LeftButton,
                             pos=window._view.control_rect(control).center().toPoint())
            self.assertEqual((window._panel.page, window._view._selected), (page, control))
        window.activateWindow()
        self.wait_for(window.isActiveWindow)
        QTest.keyClick(window._panel.fields['photo'], Qt.Key.Key_Escape)
        self.assertEqual(window._panel.page, '')
        QTest.keyClick(window, Qt.Key.Key_Escape)
        self.assertTrue(window._panel.isHidden())

    def test_picture_follows_the_controller(self):
        from src.gui import drawings
        window = self.window()
        self.wait_for(lambda: not window._scan_running)
        saved = mock.Mock()
        window.settings_changed.connect(saved)
        self.assertIs(window._view._drawing, drawings.RC)
        # Plugged in, not connected yet. A phone says nothing about the picture.
        window._show_devices([
            {'type': 'adb', 'description': 'Pixel 7 (real-time)', 'model': 'Pixel 7', 'serial': '1', 'is_dji': True},
            {'type': 'usb', 'description': 'DJI RC-N2', 'pid': 0x82, 'is_dji': True}])
        self.assertIs(window._view._drawing, drawings.RC_N)
        saved.assert_called_once_with({'last_controller': {'kind': 'rc_n', 'transport': 'usb'}})
        window.controller_found.emit('rc_pro', 'adb')
        self.assertIs(window._view._drawing, drawings.RC_PRO)
        window._panel._change('controller_model', 'rc_pro2')
        window.set_config(window._panel.config)
        self.assertIs(window._view._drawing, drawings.RC_PRO2)

    def test_controls_that_send_nothing_are_not_offered(self):
        window = self.window()
        window._set_controller('rc', 'usb')
        photo = window._view.control_rect('photo').center().toPoint()
        QTest.mouseClick(window._view, Qt.MouseButton.LeftButton, pos=photo)
        self.assertTrue(window._panel.isHidden())
        window._show_sample({'photo': True})        # it does arrive after all
        QTest.mouseClick(window._view, Qt.MouseButton.LeftButton, pos=photo)
        self.assertIn('photo', window._panel.fields)

    def test_new_controller_leaves_the_open_page_alone(self):
        window = self.window()
        self.wait_for(lambda: not window._scan_running)
        for page, name in (('profiles', 'new_profile'), ('connection', 'product_id')):
            window.open_settings(page)
            window._panel.fields[name].setText('typed')
            window._set_controller('rc_n' if page == 'profiles' else 'rc_pro', 'usb')
            self.assertEqual(window._panel.fields[name].text(), 'typed')
        self.assertIn('RC Pro', window._panel.fields['controller_model'].itemText(0))

    def test_button_that_arrives_joins_the_open_page(self):
        window = self.window()
        window._set_controller('rc', 'usb')
        window.open_settings('buttons')
        self.assertNotIn('photo', window._panel.fields)
        window._show_sample({'photo': True})
        self.assertIn('photo', window._panel.fields)

    def test_same_controller_is_saved_once(self):
        window, saved = self.window(), mock.Mock()
        window._config['last_controller']['extra'] = 1
        window._set_controller('rc2', 'adb')
        window._config['last_controller']['extra'] = 1
        window.settings_changed.connect(saved)
        window._set_controller('rc2', 'adb')
        saved.assert_not_called()

    def test_pointer_forgets_a_control_that_is_gone(self):
        view = self.window()._view
        view.set_controller('rc_pro', {'side_round'})
        view._hover('side_round')
        view.set_controller('rc_n', set())
        self.assertEqual((view._hovered, view.toolTip()), (None, ''))

    def test_chosen_device_that_is_gone(self):
        window = self.window()
        self.wait_for(lambda: not window._scan_running)
        window.on_connect_clicked = mock.Mock()
        port = {'type': 'serial', 'device': 'COM9', 'description': 'test'}
        window._show_devices([port])
        window._port_combo.setCurrentIndex(1)
        window._on_connect()
        window.set_connecting(True)
        window._update_connection(True, 'COM9')
        window._show_devices([])                    # in use: stays chosen
        self.assertEqual(window._port_combo.currentData(), {'type': 'serial', 'port': 'COM9'})
        window._update_connection(False, '')
        window._show_devices([port | {'device': 'COM11'}])
        self.assertEqual(window.on_connect_clicked.call_args, mock.call(None))
        self.assertIsNone(window._port_combo.currentData())

    def test_window_opens_where_it_was(self):
        window = self.window()
        window.restore_window_geometry({'x': 100, 'y': 90, 'width': 900, 'height': 560})
        place = window.get_window_geometry()
        window.restore_window_geometry(place)
        self.assertEqual(window.get_window_geometry(), place)
        self.assertEqual((place['x'], place['y']), (100, 90))

    def test_every_drawing_is_complete(self):
        from src.gui import controller_view, drawings
        for kind, drawing in drawings.DRAWINGS.items():
            with self.subTest(kind=kind):
                controls = {*drawing.sticks, *drawing.dials, *drawing.buttons}
                self.assertEqual(set(drawing.labels), controls)
                self.assertLessEqual(controls, set(controller_view.CONTROL_NAMES))
                for control in controls:
                    self.assertTrue(drawing.settings_view.contains(drawing.shape(control).boundingRect()))
                self.assertTrue(drawing.settings_view.contains(drawing.screen))

    def test_log_shows_messages_and_hides_the_rest(self):
        window = self.window()
        log = logging.getLogger('test')
        log.addHandler(app_log.memory_log)
        self.addCleanup(log.removeHandler, app_log.memory_log)
        log.warning('first <b>\nsecond line')
        window.open_log()
        self.assertIn('first <b>\nsecond line', window._log.text.toPlainText())
        log.error('later')
        self.wait_for(lambda: 'later' in window._log.text.toPlainText())
        window._log.level.setCurrentIndex(1)
        log.setLevel(logging.INFO)
        log.info('quiet')
        window._log._append_new()
        self.assertNotIn('quiet', window._log.text.toPlainText())
        window._log._clear()
        window._log.level.setCurrentIndex(0)
        self.assertNotIn('later', window._log.text.toPlainText())

    def test_settings_reach_every_part(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(main, 'ConfigManager',
                                  lambda: ConfigManager(os.path.join(folder, 'c.json'))):
            app = main.Application()
        app.config_mgr.save = mock.Mock()
        window = app.window = self.window()
        window.settings_changed.connect(app._apply_settings)
        window.open_settings('left_stick')
        window._panel.fields['expo'].slider.setValue(40)
        window._set_controller('rc_pro', 'adb')
        window.open_settings('buttons')
        choice = window._panel.fields['video']
        choice.setCurrentIndex(choice.findData('RS'))
        window._panel.flush()
        self.assertEqual(app.input_proc.expo['left_v'], 0.4)
        self.assertEqual(app.gamepad.button_map['video'], 'RS')
        self.assertEqual(window._view._labels['video'], 'RS')
        window._panel.switch_profile('Race')
        window.open_settings('left_stick')
        window._panel.fields['expo'].slider.setValue(90)
        window._panel.switch_profile('default')
        self.assertEqual(app.input_proc.expo['left_v'], 0.4)
        self.assertEqual(app.config['profiles']['Race']['axes']['left_v']['expo'], 0.9)
        self.assertEqual(window._profile_btn.text(), 'Profile: default')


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
