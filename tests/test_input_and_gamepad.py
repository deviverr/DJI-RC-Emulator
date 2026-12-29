"""From raw stick values to what the virtual gamepad is told."""
import os
import re
import struct
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from src import gamepad, gamepad_macos
from src.config_manager import DEFAULT_CONFIG
from src.input_processor import InputProcessor, apply_deadzone, apply_expo


def raw(**changes):
    data = dict.fromkeys(('left_h', 'left_v', 'right_h', 'right_v', 'camera', 'scroll'), 1024)
    return {**data, **changes}


class Processing(unittest.TestCase):
    def setUp(self):
        self.proc = InputProcessor()

    def test_each_stick_reaches_its_own_axis(self):
        for source, target in (('left_h', 'gamepad_left_x'), ('left_v', 'gamepad_left_y'),
                               ('right_h', 'gamepad_right_x'), ('right_v', 'gamepad_right_y')):
            for value, expected in ((1684, 32767), (364, -32767), (1024, 0)):
                out = self.proc.process(raw(**{source: value}))
                axes = {k: v for k, v in out.items() if k.startswith('gamepad_')}
                self.assertEqual(axes.pop(target), expected)
                self.assertEqual(set(axes.values()), {0})

    def test_deadzone_expo_rate_inversion(self):
        self.assertEqual(apply_deadzone(0.05, 0.1), 0.0)
        self.assertAlmostEqual(apply_deadzone(-0.55, 0.1), -0.5)
        self.assertEqual((apply_expo(1.0, 0.7), apply_expo(-1.0, 0.7)), (1.0, -1.0))
        self.assertAlmostEqual(apply_expo(0.5, 1.0), 0.125)
        self.proc.load_from_config({'axes': {'left_h': {'rate': 0.5, 'inverted': True}}})
        self.assertEqual(self.proc.process(raw(left_h=1684))['gamepad_left_x'], -16383)

    def test_remap_and_triggers(self):
        self.proc.load_from_config({
            'axis_mapping': {'gamepad_left_y': 'right_v', 'gamepad_right_y': 'left_v'},
            'trigger_mapping': {'lt_axis': 'camera', 'rt_axis': 'left_v'}})
        out = self.proc.process(raw(left_v=1684, camera=364))
        self.assertEqual((out['gamepad_left_y'], out['gamepad_right_y']), (0, 32767))
        self.assertEqual((out['left_trigger'], out['right_trigger']), (0, 255))

    def test_smoothing_settles(self):
        self.proc.load_from_config({'smoothing': {'left_h': 0.5}})
        self.proc.process(raw())
        values = [self.proc.process(raw(left_h=1684))['gamepad_left_x'] for _ in range(20)]
        self.assertEqual(values, sorted(values))
        self.assertAlmostEqual(values[0], 16383, delta=1)
        self.assertGreater(values[-1], 32700)

    def test_wheels(self):
        out = self.proc.process(raw(camera=1684, scroll=364))
        self.assertTrue(out['camera_up'] and out['scroll_down'])
        self.assertFalse(out['camera_down'] or out['scroll_up'])
        out = self.proc.process(raw(camera=1684, scroll=364))
        self.assertTrue(out['camera_up'] and out['scroll_down'])     # held: stays pressed
        out = self.proc.process(raw())
        self.assertFalse(out['camera_up'] or out['scroll_down'])


class Mapping(unittest.TestCase):
    def test_every_target_exists(self):
        self.assertEqual(set(DEFAULT_CONFIG['button_mapping']), set(gamepad.RC_BUTTON_SOURCES))
        for name in filter(None, DEFAULT_CONFIG['button_mapping'].values()):
            self.assertIn(name, gamepad.XBOX_BUTTONS)
            self.assertIn(name, gamepad_macos.BUTTON_BITS)

    def test_button_can_be_unmapped(self):
        pad = gamepad.VirtualGamepad()
        pad.load_from_config({'button_mapping': {'photo': ''}})
        pad._gamepad = mock.Mock()
        pad._push_machid({'photo': True})
        self.assertEqual(pad._gamepad.send.call_args.args[-1], 0)
        pad._push_machid({'video': True})
        self.assertEqual(pad._gamepad.send.call_args.args[-1], 1 << gamepad_macos.BUTTON_BITS['X'])

    def test_macos_up_is_negative(self):
        """HID Y axes grow downwards, unlike XInput's."""
        pad = gamepad.VirtualGamepad()
        pad._gamepad = mock.Mock()
        pad._push_machid(InputProcessor().process(raw(left_v=1684, right_v=364, left_h=1684)))
        self.assertEqual(pad._gamepad.send.call_args.args[:4], (32767, -32767, 0, 32767))

    def test_macos_permission_is_requested_and_picked_up(self):
        bridge = mock.Mock()
        bridge.open.side_effect = RuntimeError('REFUSED')
        with mock.patch.multiple(gamepad, BACKEND='machid', GAMEPAD_AVAILABLE=True,
                                 MacVirtualGamepad=mock.Mock(side_effect=RuntimeError),
                                 BridgeGamepad=lambda: bridge, find_bridge_binary=lambda: 'bridge',
                                 input_control_allowed=mock.Mock(return_value=False),
                                 ask_for_input_control=mock.Mock()):
            pad = gamepad.VirtualGamepad()
            pad.on_error = mock.Mock()
            self.assertFalse(pad.initialize())
            self.assertIn('Accessibility', pad.on_error.call_args.args[0])
            self.assertFalse(pad.retry_after_permission())      # not allowed yet
            gamepad.ask_for_input_control.assert_called_once()  # and not asked again
            gamepad.input_control_allowed.return_value = True
            bridge.open.side_effect = None
            self.assertTrue(pad.retry_after_permission())
            self.assertTrue(pad.is_initialized)

            gamepad.input_control_allowed.return_value = False
            bridge.open.side_effect = RuntimeError('REFUSED requires macOS 15 or later')
            old = gamepad.VirtualGamepad()
            self.assertFalse(old.initialize())
            self.assertFalse(old.needs_permission)      # allowing it would not help
            gamepad.ask_for_input_control.assert_called_once()

    def test_windows_backend(self):
        """The calls ViGEm would get, with a stand-in for the vgamepad package."""
        buttons = SimpleNamespace(**{v: v for v in gamepad.XBOX_BUTTONS.values()})
        with mock.patch.multiple(gamepad, vg=SimpleNamespace(XUSB_BUTTON=buttons),
                                 VGAMEPAD_AVAILABLE=True, BACKEND='vigem', create=True):
            pad = gamepad.VirtualGamepad()
            device = pad._gamepad = mock.Mock()
            pad._initialized = True
            pad.push(InputProcessor().process(raw(left_v=1684, right_h=364) | {'photo': True}))
        device.left_joystick.assert_called_once_with(0, 32767)
        device.right_joystick.assert_called_once_with(-32767, 0)
        device.press_button.assert_called_once_with('XUSB_GAMEPAD_A')
        self.assertEqual({c.args[0] for c in device.release_button.call_args_list},
                         set(gamepad.XBOX_BUTTONS.values()))
        device.update.assert_called_once_with()


@unittest.skipIf(sys.platform == 'win32', 'the bridge is a macOS program')
class BridgeStart(unittest.TestCase):
    def start(self, script):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'bridge')
            with open(path, 'w') as f:
                f.write('#!/bin/sh\n' + script)
            os.chmod(path, 0o755)
            bridge = gamepad_macos.BridgeGamepad(path)
            with mock.patch.object(gamepad_macos, 'BRIDGE_START_TIMEOUT', 0.5):
                bridge.open()
            self.addCleanup(bridge.close)
            return bridge

    def test_answers(self):
        self.assertTrue(self.start('echo READY pad; cat >/dev/null').is_open)
        with self.assertRaisesRegex(RuntimeError, 'REFUSED'):
            self.start('echo REFUSED >&2; exit 2')
        with self.assertRaisesRegex(RuntimeError, 'did not answer'):
            self.start('exec sleep 20')


@unittest.skipUnless(sys.platform == 'darwin', 'macOS only')
class Awake(unittest.TestCase):
    def test_macos_accepts_the_activity(self):
        from src.gamepad_macos import stay_awake
        self.assertTrue(stay_awake())


class HidReport(unittest.TestCase):
    def test_descriptor_describes_the_report(self):
        """Report Size x Report Count over all inputs must equal the packed size."""
        data, i, size, count, bits = gamepad_macos.REPORT_DESCRIPTOR, 0, 0, 0, 0
        while i < len(data):
            prefix, length = data[i], (0, 1, 2, 4)[data[i] & 3]
            value = int.from_bytes(data[i + 1:i + 1 + length], 'little')
            size = value if prefix == 0x75 else size
            count = value if prefix == 0x95 else count
            bits += size * count if prefix == 0x81 else 0
            i += 1 + length
        self.assertEqual(1 + bits // 8, gamepad_macos.REPORT_SIZE)
        self.assertEqual(gamepad_macos.REPORT_SIZE, 17)

    def test_bridge_gets_clamped_reports_without_repeats(self):
        bridge = gamepad_macos.BridgeGamepad('bridge')
        bridge._proc = mock.Mock()
        bridge._proc.poll.return_value = None
        for _ in range(2):
            bridge.send(40000, -40000, 1, -1, 300, -5, 0b101)
        bridge._proc.stdin.write.assert_called_once()
        self.assertEqual(struct.unpack('<BHHHHHHBHB', bridge._proc.stdin.write.call_args.args[0]),
                         (1, 65535, 0, 32769, 32767, 1023, 0, 0, 5, 0))

    def test_dpad_becomes_the_hat(self):
        def hat(*names):
            mask = sum(1 << gamepad_macos.BUTTON_BITS[n] for n in names)
            fields = struct.unpack('<BHHHHHHBHB', gamepad_macos.pack_report(0, 0, 0, 0, 0, 0, mask))
            return fields[7], fields[8]
        self.assertEqual(hat(), (0, 0))
        self.assertEqual(hat('DPad Up'), (1, 0))
        self.assertEqual(hat('DPad Right', 'DPad Down'), (4, 0))
        self.assertEqual(hat('DPad Left', 'A'), (7, 1))
        self.assertEqual(hat('DPad Left', 'DPad Right', 'RS'), (0, 1 << 14))

    def test_bridge_and_app_agree(self):
        """The bridge has its own copy of the descriptor and the report size."""
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            'xcode', 'DJIRCBridge', 'Bridge.swift')
        with open(path, encoding='utf-8') as f:
            source = f.read()
        table = source.split('let reportDescriptor: [UInt8] = [')[1].split('\n]')[0]
        code = ' '.join(line.split('//')[0] for line in table.splitlines())
        self.assertEqual(bytes(int(x, 16) for x in re.findall(r'0x[0-9A-F]{2}', code)),
                         gamepad_macos.REPORT_DESCRIPTOR)
        self.assertIn(f'let reportSize = {gamepad_macos.REPORT_SIZE}\n', source)
        self.assertIn(f'vendorID: 0x{gamepad_macos.VENDOR_ID:04X}', source)
        self.assertIn(f'productID: 0x{gamepad_macos.PRODUCT_ID:04X}', source)


if __name__ == '__main__':
    unittest.main()
