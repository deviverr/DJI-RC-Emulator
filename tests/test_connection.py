"""RCConnection against simulated controllers."""
import threading
import time
import unittest
from unittest import mock

from src import duml, rc_connection
from src.adb_transport import ADBJoystickTransport
from src.rc_connection import RCConnection
from tests.test_duml import (
    CENTERS, RM330_CALIBRATION, calibration_response, raw_response, scaled_response,
)


class FakeRM330:
    """Answers DUML over 'USB': 0xF5 is live, 0x01 is the register that lags."""
    port, is_open, pid = 'USB:DJI RC (RM330)', True, 0x1023

    def __init__(self, raw_supported=True):
        self.raw_supported, self.replies, self.tick = raw_supported, [], 0

    def open(self, pid=None):
        pass

    def close(self):
        self.is_open = False

    def write(self, packet):
        command = packet[10]
        if command == duml.CMD_ID_RAW_STICKS and self.raw_supported:
            self.tick += 1
            counts = list(CENTERS)
            counts[2] = RM330_CALIBRATION[2][0]      # left stick held up
            counts[0] += self.tick % 7               # idle ADC noise
            self.replies.append(raw_response(counts))
        elif command == duml.CMD_ID_STICK_CALIBRATION and self.raw_supported:
            self.replies.append(calibration_response(RM330_CALIBRATION))
        elif command == duml.CMD_ID_READ_STICKS:
            self.replies.append(scaled_response(32, [1024, 1024, 1500, 1024, 1024, 1024], 0x04))

    def read(self, size=512, timeout=0):
        threading.Event().wait(0.0005)
        data, self.replies = b''.join(self.replies), []
        return data or None


class FakeSerial:
    port, is_open = 'COM9', True

    def __init__(self, **_):
        self.pending = b''

    def write(self, packet):
        if packet[10] == duml.CMD_ID_READ_STICKS:
            self.pending += scaled_response(38, [364, 1024, 1684, 1024, 1024, 1024])

    def read(self, size):
        data, self.pending = self.pending[:size], self.pending[size:]
        return data

    def reset_input_buffer(self):
        self.pending = b''

    def close(self):
        self.is_open = False


class Connection(unittest.TestCase):
    def run_until_frames(self, override, wanted=20):
        connection = RCConnection()
        connection.set_device_override(override)
        frames, states, enough = [], [], threading.Event()

        def on_data(data):
            frames.append(data)
            if len(frames) >= wanted:
                enough.set()

        connection.on_stick_data = on_data
        connection.on_connection_changed = lambda up, port: states.append((up, port))
        connection.start()
        try:
            self.assertTrue(enough.wait(10), 'no stick data')
        finally:
            connection.stop()
        self.assertFalse(connection.connected)
        self.assertEqual([up for up, _ in states], [True, False])
        return connection, frames

    def test_usb_uses_the_live_register(self):
        with mock.patch.object(rc_connection, 'USBBulkTransport', FakeRM330):
            connection, frames = self.run_until_frames({'type': 'usb', 'pid': 0x1023})
        self.assertTrue(connection._use_raw_sticks)
        self.assertEqual({f['left_v'] for f in frames}, {1684})
        self.assertTrue(frames[-1]['photo'])         # buttons merged from 0x01

    def test_usb_falls_back_to_the_scaled_register(self):
        """No answer on 0xF5, or a model whose channel order was never measured."""
        for raw_supported, pid in ((False, 0x1023), (True, 0x0047)):
            def transport():
                fake = FakeRM330(raw_supported)
                fake.pid = pid
                return fake
            with self.subTest(pid=pid), \
                    mock.patch.object(rc_connection, 'USBBulkTransport', transport):
                connection, frames = self.run_until_frames({'type': 'usb', 'pid': pid})
                self.assertFalse(connection._use_raw_sticks)
                self.assertEqual({f['left_v'] for f in frames}, {1500})

    def test_serial(self):
        with mock.patch.object(rc_connection.serial, 'Serial', FakeSerial):
            _, frames = self.run_until_frames({'type': 'serial', 'port': 'COM9'})
        self.assertEqual((frames[0]['right_h'], frames[0]['left_v']), (364, 1684))

    def test_auto_detect_prefers_adb_and_reconnects_when_the_stream_dies(self):
        opened = []

        class FakeAdb(ADBJoystickTransport):
            """Sends one frame, as a controller nobody touches would."""
            alive, port, model_name = True, 'ADB:RC', 'RC'
            is_open = property(lambda self: self.alive)

            def open(self, serial=None):
                opened.append(self)
                self._axes['left_v'] = 1684
                self._last_frame = self._snapshot()

            def close(self):
                self.alive = False

        connection, frames, states = RCConnection(), [], []
        connection._reconnect_interval = 0.01
        connection.on_stick_data = frames.append
        connection.on_connection_changed = lambda up, port: states.append(up)
        serial_port = mock.Mock(return_value='COM9')
        with mock.patch.multiple(rc_connection, ADBJoystickTransport=FakeAdb,
                                 is_adb_available=lambda: True, find_dji_port=serial_port,
                                 scan_adb_devices=lambda **_: [{'serial': 'RC'}]):
            connection.start()
            try:
                self.wait_for(lambda: len(frames) > 5)       # repeated without new events
                self.assertEqual(connection._packet_count, 0)
                opened[0].alive = False
                self.wait_for(lambda: len(opened) == 2 and states[-1])
            finally:
                connection.stop()
        self.assertEqual(states, [True, False, True, False])
        self.assertEqual({f['left_v'] for f in frames}, {1684})
        serial_port.assert_not_called()

    def test_silent_usb_controller_is_dropped(self):
        connection = RCConnection()
        connection._usb = mock.Mock()
        connection._usb.read.return_value = None
        with self.assertRaisesRegex(OSError, 'No data'):
            connection._poll_loop_usb()

    def test_buttons_are_not_carried_into_a_new_connection(self):
        connection = RCConnection()
        connection._last_buttons = {'photo': True}
        with mock.patch.object(rc_connection, 'USBBulkTransport', FakeRM330):
            self.assertTrue(connection._connect_usb(0x1023))
        self.assertEqual(connection._last_buttons, {})

    def wait_for(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline, 'timed out')
            time.sleep(0.005)

    def test_connection_finished_after_stop_is_closed(self):
        connection, transport = RCConnection(), FakeRM330()
        opening, answered, states = threading.Event(), threading.Event(), []

        def slow_open(pid=None):
            opening.set()
            answered.wait(10)

        transport.open = slow_open
        connection.on_connection_changed = lambda up, port: states.append(up)
        connection.on_error = states.append
        connection.set_device_override({'type': 'usb', 'pid': 0x1023})
        with mock.patch.object(rc_connection, 'USBBulkTransport', lambda: transport):
            connection.start()
            thread = connection._thread
            opening.wait(10)
            connection.stop()
            answered.set()
            thread.join(10)
        self.assertFalse(thread.is_alive() or transport.is_open or connection.connected)
        self.assertEqual(states, [])

    def test_stop_and_start_during_a_slow_search_keeps_one_thread_at_work(self):
        connection, answered, active, most = RCConnection(), threading.Event(), [], []

        def slow_connect():
            active.append(1)
            most.append(len(active))
            answered.wait(10)
            time.sleep(0.02)
            active.pop()
            return False

        connection._connect, connection._reconnect_interval = slow_connect, 0.01
        connection.start()
        first = connection._thread
        self.wait_for(lambda: active)
        connection.stop()
        connection.start()
        answered.set()
        self.wait_for(lambda: len(most) > 4)
        self.assertFalse(first.is_alive())
        self.assertEqual(max(most), 1)
        last = connection._thread
        connection.stop()
        last.join(10)
        self.assertFalse(last.is_alive())


if __name__ == '__main__':
    unittest.main()
