"""ADB joystick transport, fed with getevent text instead of a controller."""
import unittest
from types import SimpleNamespace
from unittest import mock

from src import adb_transport as adb

CONTROLLER_INPUTS = '''I: Bus=0018 Vendor=0000 Product=0000 Version=0000
N: Name="himax-touchscreen"
H: Handlers=event2
B: ABS=261800000000003

I: Bus=0003 Vendor=2ca3 Product=1501 Version=0110
N: Name="DJI embedded joystick"
H: Handlers=event6 js0
B: ABS=3003f
'''
PHONE_INPUTS = '''I: Bus=0018 Vendor=0000 Product=0000 Version=0000
N: Name="sec_touchscreen"
H: Handlers=kbd event3
B: ABS=261800000000003
'''
DEVICES = '''List of devices attached
PHONE1    device usb:1-1 product:phone model:Some_Phone device:p transport_id:1
RC1       device usb:1-2 product:rm510 model:DJI_RC_Pro_Enterprise device:rm510 transport_id:2
LOCKED    unauthorized usb:1-3 transport_id:3
'''


def fake_run_adb(args, timeout=10.0):
    if args[0] == 'devices':
        return DEVICES
    return {'PHONE1': PHONE_INPUTS, 'RC1': CONTROLLER_INPUTS}[args[1]]


class Stream(unittest.TestCase):
    def feed(self, *lines):
        transport = adb.ADBJoystickTransport()
        transport._node = '/dev/input/event6'
        transport._ignored_nodes = {'/dev/input/event2'}
        transport._proc = SimpleNamespace(stdout=[line + '\n' for line in lines])
        frames, errors = [], []
        transport.on_data, transport.on_error = frames.append, errors.append
        transport._reader()
        self.assertEqual(transport._last_frame, frames[-1] if frames else None)
        self.assertEqual(len(errors), 1)      # the end of the stream is reported
        return frames

    @staticmethod
    def event(kind, code, value, node=6):
        return f'/dev/input/event{node}: {kind:04x} {code:04x} {value & 0xFFFFFFFF:08x}'

    def test_axes(self):
        e = self.event
        frames = self.feed(
            e(3, adb.ABS_X, -32768), e(3, adb.ABS_Y, 32767),
            e(3, adb.ABS_RX, 0), e(3, adb.ABS_RY, 16384), e(0, 0, 0),
            e(3, adb.ABS_Z, 0), e(3, adb.ABS_RZ, 255), e(0, 0, 0))
        self.assertEqual(len(frames), 2)
        self.assertEqual((frames[0]['left_h'], frames[0]['left_v'],
                          frames[0]['right_h'], frames[0]['right_v']),
                         (364, 1684, 1024, 1354))
        self.assertEqual((frames[1]['camera'], frames[1]['scroll']), (364, 1684))
        self.assertEqual(frames[1]['left_h'], 364)     # state carries over

    def test_buttons(self):
        e = self.event
        for code, name in ((adb.BTN_TR, 'photo'), (adb.BTN_TL, 'video'),
                           (adb.BTN_THUMBL, 'stick_press'), (adb.BTN_A, 'side_round'),
                           (adb.KEY_BACK, 'side_arrow')):
            down, up = self.feed(e(1, code, 1, node=4), e(0, 0, 0, node=4),
                                 e(1, code, 0, node=4), e(0, 0, 0, node=4))
            self.assertEqual([k for k, v in down.items() if v is True], [name])
            self.assertEqual(down['btn_raw'].bit_count(), 1)
            self.assertEqual(up['btn_raw'], 0)

    def test_hat(self):
        e = self.event
        up, right, rest = self.feed(
            e(3, adb.ABS_HAT0Y, -1), e(0, 0, 0),
            e(3, adb.ABS_HAT0Y, 0), e(3, adb.ABS_HAT0X, 1), e(0, 0, 0),
            e(3, adb.ABS_HAT0X, 0), e(0, 0, 0))
        self.assertEqual([k for k, v in up.items() if v is True], ['hat_up'])
        self.assertEqual([k for k, v in right.items() if v is True], ['hat_right'])
        self.assertEqual(rest['btn_raw'], 0)

    def test_noise_is_ignored(self):
        e = self.event
        self.assertEqual(self.feed(
            'add device 1: /dev/input/event6', 'garbage', '',
            e(3, adb.ABS_X, 500, node=2), e(0, 0, 0, node=2),   # touchscreen
            e(3, adb.ABS_X, 500, node=9), e(0, 0, 0, node=9),   # some other device
            e(0, 0, 0)), [])


class Devices(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(adb, '_run_adb', side_effect=fake_run_adb)
        patch.start()
        self.addCleanup(patch.stop)

    def test_scan(self):
        self.assertEqual([d['serial'] for d in adb.scan_adb_devices()], ['PHONE1', 'RC1'])
        locked = adb.scan_adb_devices(include_unauthorized=True)[-1]
        self.assertEqual((locked['serial'], locked['state']), ('LOCKED', 'unauthorized'))

    def test_joystick_node(self):
        self.assertEqual(adb.find_joystick_node('RC1'), '/dev/input/event6')
        self.assertIsNone(adb.find_joystick_node('PHONE1'))
        self.assertEqual(adb.find_ignored_nodes('RC1'), {'/dev/input/event2'})

    def test_phone_does_not_hide_a_controller_waiting_for_its_prompt(self):
        listing = '\n'.join(line for line in DEVICES.split('\n') if not line.startswith('RC1'))
        run = lambda args, timeout=10.0: listing if args[0] == 'devices' else fake_run_adb(args)
        with mock.patch.object(adb, 'find_adb', return_value='adb'), \
                mock.patch.object(adb, '_run_adb', run), \
                self.assertRaises(ConnectionError) as caught:
            adb.ADBJoystickTransport().open()
        self.assertEqual(str(caught.exception), adb.UNAUTHORIZED_HELP)

    def test_joystick_found_by_axes_when_the_name_is_new(self):
        for mask, expected in (('3003f', '/dev/input/event6'),
                               ('30000 3f', '/dev/input/event6'),   # two 32-bit words
                               ('3f 0', None)):
            text = CONTROLLER_INPUTS.replace('DJI embedded joystick', 'New joystick') \
                                    .replace('ABS=3003f', f'ABS={mask}')
            with mock.patch.object(adb, '_run_adb', return_value=text):
                self.assertEqual(adb.find_joystick_node('RC1'), expected, mask)

    def open(self, serial=None):
        transport = adb.ADBJoystickTransport()
        process = mock.Mock(stdout=[])
        process.poll.return_value = None
        with mock.patch.object(adb, 'find_adb', return_value='adb'), \
                mock.patch.object(adb.subprocess, 'Popen', return_value=process) as popen:
            transport.open(serial)
        self.addCleanup(transport.close)
        return transport, popen.call_args.args[0]

    def test_phone_listed_first_is_skipped(self):
        transport, command = self.open()
        self.assertEqual(command, ['adb', '-s', 'RC1', 'exec-out', 'getevent'])
        self.assertEqual(transport.model_name, 'DJI RC Pro Enterprise')

    def test_choosing_a_device_without_joystick_fails(self):
        with self.assertRaisesRegex(ConnectionError, 'joystick'):
            self.open('PHONE1')
        with self.assertRaisesRegex(ConnectionError, 'not connected'):
            self.open('GONE')


if __name__ == '__main__':
    unittest.main()
