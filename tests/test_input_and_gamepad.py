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
                                 BridgeGamepad=lambda kind: bridge, find_bridge_binary=lambda: 'bridge',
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


def bits_of(report, kind):
    first = 5 if kind == 'ds4' else 8
    return int.from_bytes(report[first:first + 3], 'little')


class PlayStation(unittest.TestCase):
    # What a real one sends for each button: bit number after the start of the D-pad
    BITS = {'X': 4, 'A': 5, 'B': 6, 'Y': 7, 'LB': 8, 'RB': 9, 'Back': 12, 'Start': 13, 'LS': 14, 'RS': 15,
            'Guide': 16}

    def test_descriptors_describe_the_report(self):
        for kind in ('ds4', 'ds5'):
            data, i, size, count, bits = gamepad_macos.MODELS[kind][2], 0, 0, 0, 0
            while i < len(data):
                prefix, length = data[i], (0, 1, 2, 4)[data[i] & 3]
                value = int.from_bytes(data[i + 1:i + 1 + length], 'little')
                size = value if prefix == 0x75 else size
                count = value if prefix == 0x95 else count
                bits += size * count if prefix in (0x81, ) else 0
                i += 1 + length
            self.assertEqual(1 + bits // 8, gamepad_macos.PLAYSTATION_REPORT_SIZE)

    def test_macos_reports(self):
        def report(kind, *names, sticks=(0, 0, 0, 0), triggers=(0, 0)):
            mask = sum(1 << gamepad_macos.BUTTON_BITS[name] for name in names)
            result = gamepad_macos.pack_report(*sticks, *triggers, mask, kind)
            self.assertEqual((len(result), result[0]), (64, 1))
            return result
        for kind in ('ds4', 'ds5'):
            self.assertEqual(bits_of(report(kind), kind), 8)
            for name, bit in self.BITS.items():
                self.assertEqual(bits_of(report(kind, name), kind), 8 | 1 << bit, name)
            for names, hat in ((('DPad Up',), 0), (('DPad Right', 'DPad Down'), 3), (('DPad Left',), 6),
                               (('DPad Left', 'DPad Up'), 7), (('DPad Left', 'DPad Right'), 8)):
                self.assertEqual(bits_of(report(kind, *names), kind), hat)
            self.assertEqual(report(kind)[1:5], bytes([128] * 4))
            self.assertEqual(report(kind, sticks=(40000, -40000, 16384, -32767))[1:5], bytes([255, 0, 192, 0]))
            full = report(kind, triggers=(255, 40))
            self.assertEqual(bits_of(full, kind), 8 | 3 << 10)
            self.assertEqual(tuple(full[8:10] if kind == 'ds4' else full[5:7]), (255, 40))

    def test_windows_with_the_real_package(self):
        """vgamepad's own DualShock 4, all of it but the driver."""
        import importlib.util
        found = importlib.util.find_spec('vgamepad')
        if not found:
            self.skipTest('vgamepad is not installed')
        spec = importlib.util.spec_from_file_location(
            'vgamepad_api', os.path.join(os.path.dirname(found.origin), 'api.py'))
        api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(api)
        sent = []
        made = type('Made', (api.VDS4Gamepad,), {'update': lambda pad: sent.append(
            (pad.report.bThumbLX, pad.report.bThumbLY, pad.report.bThumbRX, pad.report.bThumbRY,
             pad.report.bTriggerL, pad.report.bTriggerR, pad.report.wButtons | pad.report.bSpecial << 16))})
        made.__abstractmethods__ = frozenset()
        api.VDS4Gamepad = made
        with mock.patch.multiple(gamepad, vg=api, BACKEND='vigem', GAMEPAD_AVAILABLE=True, create=True), \
                mock.patch.object(gamepad.time, 'sleep'):
            pad = gamepad.VirtualGamepad()
            pad.load_from_config({'gamepad_type': 'ds4', 'button_mapping': {'photo': 'LT', 'video': 'DPad Left'}})
            self.assertTrue(pad.initialize())
            self.assertIsInstance(pad._gamepad, made)
            pad.push(InputProcessor().process(raw(left_v=1684, right_h=364) | {'photo': True, 'video': True}))
            self.assertEqual(sent[-1], (128, 0, 0, 128, 255, 0, 6 | 1 << 10))
            pad.push({})
            self.assertEqual(sent[-1], (128, 128, 128, 128, 0, 0, 8))
            for name, bit in self.BITS.items():
                pad.button_map = {'photo': name}
                pad.push({'photo': True})
                self.assertEqual(sent[-1][-1], 8 | 1 << bit, name)

    def test_other_kind_replaces_the_gamepad(self):
        made = []

        def make(binary=None, kind='xbox'):
            made.append(mock.Mock(kind=kind))
            return made[-1]
        with mock.patch.multiple(gamepad, BACKEND='machid', GAMEPAD_AVAILABLE=True,
                                 MacVirtualGamepad=mock.Mock(side_effect=RuntimeError),
                                 BridgeGamepad=make, find_bridge_binary=lambda: 'bridge'), \
                mock.patch.object(gamepad.pads, 'available', lambda: ['xbox', 'ds4', 'ds5']):
            pad = gamepad.VirtualGamepad()
            pad.load_from_config({'gamepad_type': 'ds4'})
            self.assertFalse(pad.switch_kind())         # not started yet
            pad.initialize()
            self.assertFalse(pad.switch_kind())
            pad.load_from_config({'gamepad_type': 'ds5'})
            self.assertTrue(pad.switch_kind())
            made[0].close.assert_called_once_with()
            self.assertEqual([one.kind for one in made], ['ds4', 'ds5'])
            pad.push({})
            made[1].send.assert_called_once()
            pad.load_from_config({'gamepad_type': 'nonsense'})
            self.assertEqual(pad.kind, 'xbox')

    def test_windows_has_no_dualsense(self):
        with mock.patch.object(gamepad.pads.sys, 'platform', 'win32'):
            self.assertEqual(gamepad.pads.from_config({'gamepad_type': 'ds5'}), 'xbox')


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
        for kind, table in (('xbox', 'reportDescriptor'), ('ds4', 'ds4Descriptor'), ('ds5', 'ds5Descriptor')):
            vendor_id, product_id, descriptor = gamepad_macos.MODELS[kind]
            text = source.split(f'let {table}: [UInt8] = [')[1].split('\n]')[0]
            code = ' '.join(line.split('//')[0] for line in text.splitlines())
            self.assertEqual(bytes(int(x, 16) for x in re.findall(r'0x[0-9A-F]{2}', code)), descriptor)
            self.assertIn(f'"{kind}": Model(vendorID: 0x{vendor_id:04X}, productID: 0x{product_id:04X},', source)
        self.assertIn(f'let reportSize = {gamepad_macos.REPORT_SIZE}\n', source)
        self.assertEqual(source.count(f'reportSize: {gamepad_macos.PLAYSTATION_REPORT_SIZE})'), 2)


if __name__ == '__main__':
    unittest.main()
