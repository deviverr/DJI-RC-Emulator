"""Config file, profiles, settings panel and version numbers."""
import json
import os
import plistlib
import re
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from src.config_manager import (  # noqa: E402
    DEFAULT_CONFIG, NEW_IN_PROFILES, ConfigManager, deep_merge, with_profile, without_profile,
)
from src.version import __version__  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Config(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, 'sub', 'config.json')

    def write(self, data: bytes):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, 'wb') as f:
            f.write(data)

    def test_first_start_writes_defaults(self):
        self.assertEqual(ConfigManager(self.path).load(), DEFAULT_CONFIG)
        with open(self.path, encoding='utf-8') as f:
            self.assertEqual(json.load(f), DEFAULT_CONFIG)

    def test_config_from_1_1_keeps_values_and_gains_defaults(self):
        self.write(b'{"poll_interval_ms": 9, "button_mapping": {"camera_up": "X"}}')
        config = ConfigManager(self.path).load()
        self.assertEqual(config['poll_interval_ms'], 9)
        self.assertEqual(config['button_mapping']['camera_up'], 'X')
        self.assertEqual(config['button_mapping']['photo'], 'A')
        self.assertTrue(config['auto_connect'])

    def test_damaged_file_does_not_stop_the_app(self):
        for data in (b'{', b'[]', b'null', b'\xff\xfe\x00', b''):
            self.write(data)
            self.assertEqual(ConfigManager(self.path).load(), DEFAULT_CONFIG, data)

    def test_impossible_values_inside_groups_are_dropped(self):
        self.write(b"""{"trigger_mapping": {"lt_axis": ["left_v"], "rt_axis": "camera"},
            "axis_mapping": {"gamepad_left_x": "right_h", "other": 5},
            "window": {"x": "left", "y": 40, "width": NaN, "height": Infinity},
            "custom_usb_pids": [null, 1.5, [], "0x1234", 77, true],
            "axes": {"left_v": {"expo": NaN, "rate": 1e300}},
            "profiles": {"b": {"trigger_mapping": {"lt_axis": {}}, "axis_mapping": {"other": []}}}}""")
        config = ConfigManager(self.path).load()
        self.assertEqual(config['trigger_mapping'], {'lt_axis': None, 'rt_axis': 'camera'})
        self.assertEqual(config['axis_mapping'], DEFAULT_CONFIG['axis_mapping'] | {'gamepad_left_x': 'right_h'})
        self.assertEqual(config['window'], {'x': None, 'y': 40, 'width': 1040, 'height': 740})
        self.assertEqual(config['custom_usb_pids'], ['0x1234', 77])
        self.assertEqual(config['axes'], DEFAULT_CONFIG['axes'])
        self.assertEqual(config['profiles'], {
            'b': NEW_IN_PROFILES | {'trigger_mapping': {'lt_axis': None}, 'axis_mapping': {}}})

    def test_values_of_the_wrong_type_do_not_stop_the_app(self):
        from src.input_processor import InputProcessor
        for key in DEFAULT_CONFIG:
            for bad in (None, 'text', [], 7):
                self.write(json.dumps({key: bad}).encode())
                config = ConfigManager(self.path).load()
                if DEFAULT_CONFIG[key] is not None and key != 'theme':
                    self.assertIsInstance(bad if config[key] == bad else config[key],
                                          (int, float) if type(DEFAULT_CONFIG[key]) in (int, float)
                                          else type(DEFAULT_CONFIG[key]), (key, bad))
        self.write(b'{"axis_mapping": {"gamepad_left_x": null}, "active_profile": null,'
                   b' "profiles": {"a": 1, "b": {"axes": null}}}')
        config = ConfigManager(self.path).load()
        self.assertEqual((config['axis_mapping']['gamepad_left_x'], config['active_profile']), ('', 'default'))
        self.assertEqual(config['profiles'], {'b': NEW_IN_PROFILES | {'axes': DEFAULT_CONFIG['axes']}})
        processor = InputProcessor()
        processor.load_from_config(config)
        self.assertEqual(processor.process({'left_h': 1684})['gamepad_left_x'], 0)

    def test_deleted_profile_stays_deleted(self):
        manager = ConfigManager(self.path)
        manager.load()
        manager.update({'profiles': {'a': {}, 'b': {}}})
        manager.update({'profiles': {'b': {}}})
        self.assertEqual(ConfigManager(self.path).load()['profiles'], {'b': NEW_IN_PROFILES})

    def test_defaults_are_never_modified(self):
        before = json.dumps(DEFAULT_CONFIG)
        manager = ConfigManager(self.path)
        manager.load()['axes']['left_h']['expo'] = 0.9
        manager.config['custom_usb_pids'].append('0x1')
        self.assertEqual(json.dumps(DEFAULT_CONFIG), before)


class OldProfiles(unittest.TestCase):
    setUp, write = Config.setUp, Config.write

    def test_settings_in_use_do_not_overwrite_a_saved_profile(self):
        self.write(b'{"active_profile": "Race", "poll_interval_ms": 9, "camera_button_threshold": 0.5,'
                   b' "profiles": {"Race": {"camera_button_threshold": 0.3, "poll_interval_ms": 1}}}')
        config = ConfigManager(self.path).load()
        self.assertEqual(config['active_profile'], 'default')
        race = with_profile(config, 'Race')
        self.assertEqual(race['camera_button_threshold'], 0.3)
        self.assertEqual(race['poll_interval_ms'], 9)       # belongs to the computer
        self.assertEqual(race['button_mapping'], DEFAULT_CONFIG['button_mapping'])
        self.assertEqual(with_profile(race, 'default')['camera_button_threshold'], 0.5)


    def test_new_settings_do_not_spread_to_old_profiles(self):
        self.write(b'{"active_profile": "default", "profiles_follow_edits": true,'
                   b' "profiles": {"Race": {"button_mapping": {"camera_up": "X"}}}}')
        config = ConfigManager(self.path).load()
        config.update(gamepad_type='ds4', stick_button_threshold=0.3)
        config['button_mapping'].update(left_stick_up='key:W', photo='B')
        race = with_profile(config, 'Race')
        self.assertEqual((race['gamepad_type'], race['stick_button_threshold']), ('xbox', 0.6))
        mapping = race['button_mapping']
        self.assertEqual((mapping['left_stick_up'], mapping['camera_up'], mapping['photo']), ('', 'X', 'B'))
        self.assertEqual(with_profile(race, 'default')['button_mapping']['left_stick_up'], 'key:W')


class Profiles(unittest.TestCase):
    def test_follow_edits_and_are_independent(self):
        race = with_profile(DEFAULT_CONFIG, 'Race')
        race['axes']['left_h']['expo'] = 0.7
        default = with_profile(race, 'default')
        self.assertEqual(default['axes'], DEFAULT_CONFIG['axes'])
        self.assertEqual(with_profile(default, 'Race')['axes']['left_h']['expo'], 0.7)

    def test_deleting_the_active_one_switches(self):
        race = with_profile(DEFAULT_CONFIG, 'Race')
        left = without_profile(race, 'Race')
        self.assertEqual((left['active_profile'], list(left['profiles'])), ('default', ['default']))
        self.assertEqual(without_profile(DEFAULT_CONFIG, 'default'), DEFAULT_CONFIG)


class Panel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def panel(self, config):
        from src.gui.settings_panel import SettingsPanel
        panel = SettingsPanel(config)
        self.addCleanup(panel.deleteLater)
        self.changes = []
        panel.settings_changed.connect(self.changes.append)
        return panel

    def opened(self, page, config):
        panel = self.panel(config)
        panel.show_page(page)
        return panel

    def test_every_setting_can_be_reached(self):
        """Nothing that could be set in 1.2 may be missing."""
        from src.gamepad import RC_BUTTON_SOURCES
        from src.gui.settings_panel import PAGES
        panel, found = self.panel(DEFAULT_CONFIG | {'controller_model': 'rc_pro'}), set()
        for page in PAGES:
            panel.show_page(page)
            found |= set(panel.fields)
        self.assertLessEqual({
            'expo', 'rate', 'deadzone', 'smoothing', 'inverted', 'segment_v', 'segment_h',
            *RC_BUTTON_SOURCES, *DEFAULT_CONFIG['axis_mapping'], *DEFAULT_CONFIG['trigger_mapping'],
            'segment_1', 'segment_2', 'segment_3', 'segment_4', 'camera_button_threshold', 'stick_button_threshold', 'segment_xbox', 'segment_ds4',
            'auto_connect', 'reconnect_interval_s', 'poll_interval_ms', 'rc_model_override',
            'product_id', 'controller_model', 'profile', 'new_profile', 'segment_dark', 'detailed_log'}, found)

    def test_long_profile_name_fits(self):
        panel = self.opened('profiles', DEFAULT_CONFIG | {
            'active_profile': 'W' * 40, 'profiles': {'W' * 40: {}, 'M' * 40: {}}})
        self.assertLessEqual(panel._scroll.widget().minimumSizeHint().width(), 390)

    def test_only_buttons_that_arrive_are_listed(self):
        buttons = lambda kind, transport: [  # noqa: E731
            name for name in self.opened('buttons', DEFAULT_CONFIG | {
                'last_controller': {'kind': kind, 'transport': transport}}).fields
            if name in DEFAULT_CONFIG['button_mapping']]
        dials = ['camera_up', 'camera_down', 'scroll_up', 'scroll_down']
        self.assertEqual(buttons('rc', 'usb'), dials)
        self.assertEqual(buttons('rc', 'adb'), dials)
        self.assertEqual(buttons('rc_n', 'serial'), dials[:2])
        self.assertEqual(len(buttons('rc_pro', 'adb')), 13)
        self.assertEqual(buttons('nonsense', None), dials)

    def test_opening_every_page_changes_nothing(self):
        from src.gui.settings_panel import PAGES
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        for axis in config['axes'].values():
            axis.update(expo=0.29, rate=0.57, deadzone=0.07)
        config['smoothing']['left_h'] = 0.58
        panel = self.panel(config)
        for page in PAGES:
            panel.show_page(page)
        panel.flush()
        self.assertEqual((self.changes, panel.config), ([], config))

    def test_unmapped_button_stays_unmapped(self):
        panel = self.panel(DEFAULT_CONFIG | {'controller_model': 'rc_pro'})
        panel.show_control('photo')
        choice = panel.fields['photo']
        self.assertEqual(choice.currentData(), 'A')
        choice.setCurrentIndex(choice.findData(''))
        panel.flush()
        saved = deep_merge(panel.config, self.changes[-1])
        self.assertEqual(saved['button_mapping']['photo'], '')
        again = self.panel(saved)
        again.show_page('buttons')
        self.assertEqual(again.fields['photo'].currentData(), '')

    def test_modes(self):
        from src.gui.settings_panel import control_labels
        panel = self.panel(DEFAULT_CONFIG)
        panel.show_page('layout')
        self.assertTrue(panel.fields['segment_2'].isChecked())
        panel.fields['segment_4'].click()
        self.assertEqual(panel.config['axis_mapping'], {
            'gamepad_left_x': 'right_h', 'gamepad_left_y': 'right_v',
            'gamepad_right_x': 'left_h', 'gamepad_right_y': 'left_v'})
        self.assertTrue(panel.fields['segment_4'].isChecked())
        self.assertEqual(control_labels(panel.config)['left_stick'], 'Xbox right stick')

    def test_enter_does_not_delete_the_field_it_was_pressed_in(self):
        import shiboken6
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        panel = self.panel(DEFAULT_CONFIG)
        for page, name, text in (('profiles', 'new_profile', 'Race'), ('connection', 'product_id', '1a2b')):
            panel.show_page(page)
            entry = panel.fields[name]
            entry.setText(text)
            alive = []
            entry.returnPressed.connect(lambda e=entry: alive.append(shiboken6.isValid(e)))
            QTest.keyClick(entry, Qt.Key.Key_Return)
            self.assertEqual(alive, [True])
        self.assertEqual(panel.config['active_profile'], 'Race')
        self.assertEqual(panel.config['custom_usb_pids'], ['0x1A2B'])

    def test_product_id(self):
        panel = self.panel(DEFAULT_CONFIG)
        panel.show_page('connection')
        for text, expected in (('nonsense', []), ('0x12345', []), ('1a2b', ['0x1A2B']),
                               ('0x1A2B', ['0x1A2B'])):
            panel.fields['product_id'].setText(text)
            panel._add_product_id()
            self.assertEqual(panel.config['custom_usb_pids'], expected, text)

    def test_reset_of_one_page_leaves_the_others(self):
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        config['axes']['left_h']['expo'] = config['axes']['right_h']['expo'] = 0.5
        panel = self.panel(config)
        panel.show_page('left_stick')
        panel.reset_page()
        self.assertEqual(self.changes[-1]['axes']['left_h']['expo'], 0.0)
        self.assertEqual(panel.config['axes']['right_h']['expo'], 0.5)


class Wizard(unittest.TestCase):
    @unittest.skipUnless(sys.platform == 'win32', 'ViGEm is Windows only')
    def test_reports_the_driver_state(self):
        from src import gamepad
        from src.gui.setup_wizard import check_missing_deps
        for installed in (True, False):
            with mock.patch.object(gamepad, 'VGAMEPAD_AVAILABLE', installed):
                self.assertEqual('vigem' in check_missing_deps(), not installed)


class Version(unittest.TestCase):
    def test_same_number_everywhere(self):
        with open(os.path.join(ROOT, 'README.md'), encoding='utf-8') as f:
            self.assertIn(f'<strong>v{__version__}</strong>', f.read())
        with open(os.path.join(ROOT, 'xcode', 'DJIRCBridge.xcodeproj', 'project.pbxproj'),
                  encoding='utf-8') as f:
            project = f.read()
        self.assertEqual(set(re.findall(r'MARKETING_VERSION = ([\d.]+);', project)), {__version__})
        self.assertNotIn('DEVELOPMENT_TEAM', project)
        with open(os.path.join(ROOT, 'xcode', 'DJIRCBridge', 'Info.plist'), 'rb') as f:
            self.assertEqual(plistlib.load(f)['CFBundleShortVersionString'], '$(MARKETING_VERSION)')


if __name__ == '__main__':
    unittest.main()
