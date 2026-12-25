"""Config file, settings dialog and version numbers."""
import json
import os
import plistlib
import re
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from src.config_manager import DEFAULT_CONFIG, ConfigManager  # noqa: E402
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

    def test_deleted_profile_stays_deleted(self):
        manager = ConfigManager(self.path)
        manager.load()
        manager.update({'profiles': {'a': {}, 'b': {}}})
        manager.update({'profiles': {'b': {}}})
        self.assertEqual(ConfigManager(self.path).load()['profiles'], {'b': {}})

    def test_defaults_are_never_modified(self):
        before = json.dumps(DEFAULT_CONFIG)
        manager = ConfigManager(self.path)
        manager.load()['axes']['left_h']['expo'] = 0.9
        manager.config['custom_usb_pids'].append('0x1')
        self.assertEqual(json.dumps(DEFAULT_CONFIG), before)


class Dialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, config):
        from src.gui.settings_dialog import SettingsDialog
        dialog = SettingsDialog(config)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_unmapped_button_stays_unmapped(self):
        from src.config_manager import deep_merge
        dialog = self.dialog(json.loads(json.dumps(DEFAULT_CONFIG)))
        combo = dialog._widgets['btn_photo']
        self.assertEqual(combo.currentData(), 'A')
        combo.setCurrentIndex(combo.findData(''))
        saved = deep_merge(DEFAULT_CONFIG, dialog._gather_values())
        self.assertEqual(saved['button_mapping']['photo'], '')
        self.assertEqual(self.dialog(saved)._widgets['btn_photo'].currentData(), '')

    def test_profile_from_1_1_keeps_newer_settings(self):
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        config['auto_connect'] = False
        config['profiles'] = {'old': {'button_mapping': {'camera_up': 'X'}}}
        dialog = self.dialog(config)
        dialog._profile_list.setCurrentRow(0)
        dialog._load_profile()
        values = dialog._gather_values()
        self.assertEqual(values['button_mapping'],
                         {**DEFAULT_CONFIG['button_mapping'], 'camera_up': 'X'})
        self.assertFalse(values['auto_connect'])

    def test_opening_and_applying_changes_nothing(self):
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        for axis in config['axes'].values():
            axis.update(expo=0.29, rate=0.57, deadzone=0.07)
        config['smoothing']['left_h'] = 0.58
        values = self.dialog(config)._gather_values()
        self.assertEqual({k: config[k] for k in values}, values)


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
