"""Keys, mouse, media and app functions on the controls. Nothing is really pressed here."""
import copy
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import main  # noqa: E402
from src import assignments, gamepad, keys  # noqa: E402
from src.assignments import Assignments, action_name  # noqa: E402
from src.config_manager import DEFAULT_CONFIG, ConfigManager  # noqa: E402
from src.input_processor import InputProcessor  # noqa: E402
from tests.test_input_and_gamepad import raw  # noqa: E402


def calls(sender):
    return [(name, *args) for name, args, _ in sender.method_calls]


class Pressing(unittest.TestCase):
    def setUp(self):
        self.sender, self.app = mock.Mock(), mock.Mock()
        self.does = Assignments(self.app, self.sender)

    def sent(self):
        result = calls(self.sender)
        self.sender.reset_mock()
        return result

    def test_key_is_held_as_long_as_the_control(self):
        self.does.load({'camera_up': 'key:Ctrl+F5'})
        for _ in range(3):
            self.does.update({'camera_up': True})
        self.assertEqual(self.sent(), [('key', 'Ctrl', True), ('key', 'F5', True)])
        self.does.update({'camera_up': False})
        self.assertEqual(self.sent(), [('key', 'F5', False), ('key', 'Ctrl', False)])

    def test_key_of_two_controls_stays_until_both_are_released(self):
        self.does.load({'left_stick_up': 'key:Shift+W', 'camera_up': 'key:W'})
        self.does.update({'left_stick_up': True, 'camera_up': True})
        self.assertEqual(self.sent(), [('key', 'Shift', True), ('key', 'W', True)])
        self.does.update({'camera_up': True})
        self.assertEqual(self.sent(), [('key', 'Shift', False)])
        self.does.update({})
        self.assertEqual(self.sent(), [('key', 'W', False)])

    def test_pause_and_own_window_let_go(self):
        self.does.load({'photo': 'mouse:left', 'video': 'app:pause'})
        self.does.update({'photo': True})
        self.does.update({'photo': True}, paused=True)
        self.assertEqual(self.sent(), [('button', 'left', True), ('button', 'left', False)])
        self.does.update({'video': True}, paused=True)      # or nobody could end the pause
        self.app.assert_called_once_with('pause')
        self.does.mute(True)
        self.does.update({'photo': True})
        self.assertEqual(self.sent(), [])

    def test_nothing_stays_pressed_without_a_new_sample(self):
        for end in (lambda: self.does.mute(True), self.does.release,
                    lambda: self.does.load({'photo': 'key:S', 'video': 'mouse:wheel_up'})):
            self.does.mute(False)
            self.does.update({})
            self.does.load({'photo': 'key:W', 'video': 'mouse:wheel_up'})
            self.does.update({'photo': True, 'video': True})
            end()
            self.assertEqual(self.sent(), [('key', 'W', True), ('wheel', 1), ('key', 'W', False)])

    def test_functions_run_once_per_push(self):
        self.does.load({'camera_up': 'app:next_profile', 'photo': 'media:play'})
        for _ in range(3):
            self.does.update({'camera_up': True, 'photo': True})
        self.does.update({})
        self.app.assert_called_once_with('next_profile')
        self.assertEqual(self.sent(), [('media', 'play')])

    def test_control_still_pushed_after_a_change_does_nothing_new(self):
        """The dial that switched the profile must not press its key in the new one."""
        self.does.load({'camera_up': 'app:next_profile', 'photo': 'A'})
        self.does.update({'camera_up': True, 'photo': True})
        self.does.load({'camera_up': 'Y', 'photo': 'A'})
        for_games = self.does.update({'camera_up': True, 'photo': True})
        self.assertEqual((for_games['camera_up'], for_games['photo']), (False, True))
        self.does.update({'photo': True})
        self.assertTrue(self.does.update({'camera_up': True})['camera_up'])
        self.does.load({'camera_up': 'key:W'})
        self.does.update({'camera_up': True})
        self.assertEqual(self.sent(), [])

    def test_wheel_turns_at_once_and_goes_on(self):
        self.does.load({'camera_up': 'mouse:wheel_up'})
        self.does.update({'camera_up': True})
        self.assertEqual(self.sent(), [('wheel', 1)])
        with mock.patch.object(assignments, 'REPEAT_AFTER', 0.02):
            self.does.update({})
            self.does.update({'camera_up': True})       # and then no more samples, as over ADB
            time.sleep(0.4)
        self.does.update({})
        self.assertGreater(len(self.sent()), 3)
        time.sleep(0.05)
        self.assertEqual(self.sent(), [])

    def test_pointer_follows_the_travel(self):
        proc = InputProcessor()
        self.does.load({'right_stick_right': 'mouse:move_right', 'right_stick_up': 'mouse:move_up'})

        def moved(**sticks):
            self.sender.reset_mock()
            self.does.update(proc.process(raw(**sticks)))
            time.sleep(0.25)
            self.does.update({})
            return [sum(axis) for axis in zip((0, 0), *(args for _, *args in calls(self.sender)))]
        self.assertEqual(moved(right_h=1040), [0, 0])       # at rest
        slow, fast = moved(right_h=1350), moved(right_h=1684, right_v=1684)
        self.assertTrue(0 < slow[0] < fast[0] / 2 and slow[1] == 0, (slow, fast))
        self.assertLess(fast[1], 0)                         # the screen counts downwards

    def test_nonsense_presses_nothing(self):
        for action in ('key:', 'key:Foo', 'key:Ctrl+', 'mouse:foo', 'media:', 'app:', 'what:ever', ':', 'Z'):
            self.does.load({'photo': action})
            self.does.update({'photo': True})
            self.does.update({})
            action_name(action)
        self.assertEqual(self.sent(), [])

    def test_failure_is_reported_once(self):
        self.sender.key.side_effect = OSError('refused')
        self.does.load({'photo': 'key:W'})
        with self.assertLogs('src.assignments', 'ERROR') as log:
            for state in (True, False, True):
                self.does.update({'photo': state})
        self.assertEqual(len(log.records), 1)


    def test_refused_key_is_tried_again(self):
        self.does.load({'photo': 'key:W'})
        for state in (True, False):
            with self.assertLogs('src.assignments', 'ERROR'):
                self.sender.key.side_effect = OSError('refused')
                self.does.update({'photo': state})
            self.sender.key.side_effect = None
            self.sent()
            self.does.update({'photo': state})
            self.does.update({'photo': state})
            self.assertEqual(self.sent(), [('key', 'W', state)])


class Directions(unittest.TestCase):
    def test_every_stick_direction(self):
        proc = InputProcessor()
        proc.load_from_config({'axes': {'left_v': {'inverted': True}}})     # concerns the Xbox stick only
        for axis, value, name in (('left_v', 1684, 'left_stick_up'), ('left_v', 364, 'left_stick_down'),
                                  ('left_h', 364, 'left_stick_left'), ('left_h', 1684, 'left_stick_right'),
                                  ('right_v', 1684, 'right_stick_up'), ('right_h', 364, 'right_stick_left')):
            out = proc.process(raw(**{axis: value}))
            self.assertEqual([key for key in out if '_stick_' in key and out[key]], [name])

    def test_shaking_at_the_threshold_presses_once(self):
        proc = InputProcessor()
        at = lambda share: proc.process(raw(left_v=1024 + round(660 * share)))['left_stick_up']  # noqa: E731
        self.assertEqual([at(share) for share in (.59, .61, .58, .61, .54, .58)],
                         [False, True, True, True, False, False])

    def test_threshold_at_the_end_can_be_reached(self):
        proc = InputProcessor()
        proc.load_from_config({'camera_button_threshold': 1.0})
        self.assertTrue(proc.process(raw(camera=1684))['camera_up'])

    def test_dial_moves_an_xbox_stick(self):
        proc = InputProcessor()
        proc.load_from_config({'axis_mapping': {'gamepad_right_y': 'camera'}})
        self.assertEqual(proc.process(raw(camera=1684, right_v=364))['gamepad_right_y'], 32767)
        self.assertEqual(proc.process(raw(camera=1030))['gamepad_right_y'], 0)


class Triggers(unittest.TestCase):
    def test_control_pulls_a_trigger(self):
        pad = gamepad.VirtualGamepad()
        pad.load_from_config({'button_mapping': {'photo': 'LT', 'camera_up': 'Guide', 'video': 'key:W'}})
        pad._gamepad = mock.Mock()
        pad._push_machid({'photo': True, 'camera_up': True, 'video': True, 'right_trigger': 40})
        self.assertEqual(pad._gamepad.send.call_args.args[-3:], (255, 40, 1 << 12))


class KeyTable(unittest.TestCase):
    def test_no_code_is_used_twice(self):
        for column in (0, 1):
            codes = [pair[column] for pair in keys.KEYS.values() if pair[column] is not None]
            self.assertEqual(len(codes), len(set(codes)))

    @unittest.skipUnless(sys.platform == 'win32', 'Windows scan codes')
    def test_windows_agrees(self):
        import ctypes
        user32 = ctypes.WinDLL('user32')
        user32.MapVirtualKeyExW.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
        user32.GetKeyboardLayoutList.argtypes = [ctypes.c_int, ctypes.c_void_p]
        installed = (ctypes.c_void_p * 20)()
        count = user32.GetKeyboardLayoutList(20, installed)
        us = next((handle for handle in installed[:count] if (handle or 0) & 0xFFFFFFFF == 0x04090409), None)
        if us is None:
            self.skipTest('no US layout installed')
        virtual = lambda name: user32.MapVirtualKeyExW(  # noqa: E731
            keys.KEYS[name][0] & 0xFF | (0xE000 if keys.KEYS[name][0] > 0xFF else 0), 3, us)
        expected = {name: ord(name) for name in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'}
        expected |= {f'F{i}': 0x6F + i for i in range(1, 25)}
        expected |= dict(zip(";=,-./`[\\]'", (0xBA, 0xBB, 0xBC, 0xBD, 0xBE, 0xBF, 0xC0, 0xDB, 0xDC, 0xDD, 0xDE)))
        expected |= {'Space': 0x20, 'Enter': 0x0D, 'Esc': 0x1B, 'Tab': 9, 'Backspace': 8, 'Caps Lock': 0x14,
                     'Page Up': 0x21, 'Page Down': 0x22, 'End': 0x23, 'Home': 0x24, 'Left': 0x25, 'Up': 0x26,
                     'Right': 0x27, 'Down': 0x28, 'Insert': 0x2D, 'Delete': 0x2E, 'Cmd': 0x5B, 'Menu': 0x5D,
                     'Shift': 0xA0, 'Ctrl': 0xA2, 'Alt': 0xA4, 'Num Plus': 0x6B, 'Num -': 0x6D, 'Num /': 0x6F,
                     'Num Enter': 0x0D, 'Scroll Lock': 0x91}
        self.assertEqual({name: virtual(name) for name in expected}, expected)

    def test_names(self):
        with mock.patch.object(sys, 'platform', 'win32'):
            self.assertEqual(action_name('key:Alt+Cmd+Num Plus'), "Alt + Win + Num +")
            self.assertEqual(keys.split_keys('Print Screen'), ['Print Screen'])
        with mock.patch.object(sys, 'platform', 'darwin'):
            self.assertEqual(action_name('key:Alt+Cmd+Num Plus'), "Option + Cmd + Num +")
            self.assertEqual(keys.split_keys('Print Screen'), [])
        self.assertEqual((action_name('mouse:left'), action_name('LT'), action_name('')), ("Left click", 'LT', ''))


@unittest.skipUnless(keys.AVAILABLE, 'Windows and macOS only')
class Choosing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def press(self, dialog, qt_key, name=None, up=False):
        code = keys.KEYS[name][sys.platform == 'darwin'] if name else 0
        event = QKeyEvent(QEvent.Type.KeyRelease if up else QEvent.Type.KeyPress, qt_key,
                          Qt.KeyboardModifier.NoModifier, code, code, 0, "")
        QApplication.sendEvent(dialog, event)

    def dialog(self):
        from src.gui.key_dialog import KeyDialog
        dialog = KeyDialog("Left dial, up")
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_keys_are_recognised(self):
        control = Qt.Key.Key_Meta if sys.platform == 'darwin' else Qt.Key.Key_Control
        for qt_key, name in ((Qt.Key.Key_W, 'W'), (0x426, 'W'), (Qt.Key.Key_Escape, 'Esc'),
                             (Qt.Key.Key_Tab, 'Tab'), (Qt.Key.Key_A, 'A'), (Qt.Key.Key_Return, 'Enter')):
            dialog = self.dialog()
            self.press(dialog, qt_key, name)        # 0x426 is the same key with a Cyrillic layout
            self.assertEqual((dialog.action, dialog.result()), (f'key:{name}', 1))
        dialog = self.dialog()
        self.press(dialog, control)
        self.assertEqual(dialog.shown.text(), "Ctrl + \u2026")
        self.press(dialog, Qt.Key.Key_Shift)
        self.press(dialog, Qt.Key.Key_F5, 'F5')
        self.assertEqual(dialog.action, 'key:Ctrl+Shift+F5')
        dialog = self.dialog()
        self.press(dialog, Qt.Key.Key_Return, 'Enter', up=True)     # opened the window
        self.press(dialog, Qt.Key.Key_Shift)
        self.assertEqual(dialog.action, '')
        self.press(dialog, Qt.Key.Key_Shift, up=True)
        self.assertEqual(dialog.action, 'key:Shift')
        dialog = self.dialog()
        self.press(dialog, Qt.Key.Key_Alt)
        QApplication.sendEvent(dialog, QEvent(QEvent.Type.WindowDeactivate))    # Alt+Tab
        self.press(dialog, Qt.Key.Key_W, 'W')
        self.assertEqual(dialog.action, 'key:W')

    def panel(self, page, config=DEFAULT_CONFIG):
        from src.gui.settings_panel import SettingsPanel
        panel = SettingsPanel(copy.deepcopy(config))
        self.addCleanup(panel.deleteLater)
        panel.show_page(page)
        return panel

    def choose(self, panel, name, action, recorded=None):
        from src.gui import settings_panel
        with mock.patch.object(settings_panel.KeyDialog, 'exec',
                               lambda dialog: setattr(dialog, 'action', recorded or '')):
            choice = panel.fields[name]
            self.assertGreaterEqual(choice.findData(action), 0, action)
            choice.setCurrentIndex(choice.findData(action))
            QApplication.processEvents()
        return panel.fields[name].currentData()

    def test_choice_of_a_key(self):
        panel = self.panel('buttons')
        self.assertEqual(self.choose(panel, 'camera_up', 'key:?', 'key:Space'), 'key:Space')
        self.assertEqual(self.choose(panel, 'camera_up', 'key:?'), 'key:Space')     # cancelled
        self.assertEqual(panel.config['button_mapping']['camera_up'], 'key:Space')
        self.assertEqual(self.choose(panel, 'camera_up', 'media:mute'), 'media:mute')
        panel.show_page('left_stick')
        self.assertEqual(self.choose(panel, 'left_stick_up', 'key:?', 'key:W'), 'key:W')
        from src.gui.settings_panel import control_labels
        labels = control_labels(panel.config)
        self.assertEqual((labels['left_stick'], labels['left_dial']), ("Xbox left stick and W", "Mute and B"))

    def test_names_follow_the_gamepad(self):
        from src.gui.settings_panel import control_labels
        panel = self.panel('gamepad')
        panel.fields['segment_ds4'].click()
        labels = control_labels(panel.config)
        self.assertEqual((labels['left_stick'], labels['left_dial']), ("DualShock 4 left stick", "Triangle and Circle"))
        panel.show_page('buttons')
        self.assertEqual(panel.fields['camera_up'].currentText(), "Triangle")
        panel.show_page('gamepad')
        panel.reset_page()
        self.assertEqual(panel.config, DEFAULT_CONFIG)

    def test_reset_keeps_the_other_page(self):
        panel = self.panel('buttons')
        self.choose(panel, 'camera_up', 'mouse:left')
        panel.show_page('left_stick')
        self.choose(panel, 'left_stick_up', 'mouse:right')
        panel.show_page('buttons')
        panel.reset_page()
        mapping = panel.config['button_mapping']
        self.assertEqual((mapping['camera_up'], mapping['left_stick_up']), ('Y', 'mouse:right'))
        panel.show_page('left_stick')
        panel.reset_page()
        self.assertEqual(panel.config, DEFAULT_CONFIG)

    def test_every_option_has_a_name_and_works(self):
        from src.gui.settings_panel import OTHER_KEY, action_options
        with mock.patch.object(assignments.keys, 'create_sender'):
            for name, *value in action_options('key:W'):
                self.assertTrue(name)
                kind, _, rest = value[0].partition(':') if value else ('', '', '')
                if rest and value[0] != OTHER_KEY:
                    sender, on_app = mock.Mock(), mock.Mock()
                    does = Assignments(on_app, sender)
                    does.load({'photo': value[0]})
                    does.update({'photo': True})
                    time.sleep(0.03 if 'move' in rest else 0)
                    does.update({})
                    self.assertTrue(sender.method_calls or on_app.called, value)
                elif value and value[0] and value[0] != OTHER_KEY:
                    self.assertIn(kind, {*gamepad.XBOX_BUTTONS, 'LT', 'RT'})


class InTheApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_dial_switches_the_profile_and_pauses(self):
        from src.gui import main_window
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(main, 'ConfigManager', lambda: ConfigManager(os.path.join(folder, 'c.json'))), \
                mock.patch.object(main_window, 'scan_all_devices', lambda probe_claim: []), \
                mock.patch.object(gamepad, 'BACKEND', 'machid'):
            app = main.Application()
            app.assignments._sender = sender = mock.Mock()
            app.gamepad._gamepad, app.gamepad._initialized = mock.Mock(), True
            window = app.window = main_window.MainWindow(app.config)
            window.settings_changed.connect(app._apply_settings)
            window.pause_wanted.connect(app._set_paused)
            window._panel.switch_profile('Race')
            window._panel._change('button_mapping', 'key:W', 'camera_up')
            window._panel.switch_profile('default')
            window._panel._change('button_mapping', 'app:next_profile', 'camera_up')
            window._panel._change('button_mapping', 'app:pause', 'camera_down')
            window._panel.flush()
            window._update_connection(True, 'USB:x')
            with mock.patch.object(QApplication, 'activeModalWidget', return_value=window):
                app._on_stick_data(raw(camera=1684))
                self.app.processEvents()
            self.assertEqual(app.config['active_profile'], 'default')   # a key was being chosen
            app._on_stick_data(raw())
            app._on_stick_data(raw(camera=1684))
            self.app.processEvents()
            self.assertEqual(app.config['active_profile'], 'Race')
            app._on_stick_data(raw(camera=1684))
            self.assertEqual(calls(sender), [])
            app._on_stick_data(raw())
            app._on_stick_data(raw(camera=1684))
            self.assertEqual(calls(sender), [('key', 'W', True)])
            app._on_connection_changed(False, '')
            self.assertEqual(calls(sender)[-1], ('key', 'W', False))
            window._panel.switch_profile('default')
            window._update_connection(True, 'USB:x')
            app._on_stick_data(raw(camera=364, left_v=1684))
            self.app.processEvents()
            self.assertEqual(window._view.screen.title.text(), 'Paused')
            self.assertEqual(app.gamepad._gamepad.send.call_args.args, (0,) * 7)
            window.pause_wanted.emit(False)
            app._on_stick_data(raw(camera=364, left_v=1684))
            self.app.processEvents()
            self.assertEqual(window._view.screen.title.text(), 'Ready to play')
            self.assertEqual(app.gamepad._gamepad.send.call_args.args[1], -32767)
            app._on_app_state(Qt.ApplicationState.ApplicationActive)
            self.assertTrue(app.assignments._muted)
            window.close()
            window.deleteLater()
            QApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)


if __name__ == '__main__':
    unittest.main()
