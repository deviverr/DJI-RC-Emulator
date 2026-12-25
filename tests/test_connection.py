"""RCConnection against simulated controllers."""
import threading
import unittest
from unittest import mock

from src import duml, rc_connection
from src.rc_connection import RCConnection
from tests.test_duml import (
    CENTERS, RM330_CALIBRATION, calibration_response, raw_response, scaled_response,
)


class FakeRM330:
    """Answers DUML over 'USB': 0xF5 is live, 0x01 is the register that lags."""
    port, is_open = 'USB:DJI RC (RM330)', True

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
        with mock.patch.object(rc_connection, 'USBBulkTransport', lambda: FakeRM330(False)):
            connection, frames = self.run_until_frames({'type': 'usb', 'pid': 0x0047})
        self.assertFalse(connection._use_raw_sticks)
        self.assertEqual({f['left_v'] for f in frames}, {1500})

    def test_serial(self):
        with mock.patch.object(rc_connection.serial, 'Serial', FakeSerial):
            _, frames = self.run_until_frames({'type': 'serial', 'port': 'COM9'})
        self.assertEqual((frames[0]['right_h'], frames[0]['left_v']), (364, 1684))

    def test_connection_finished_after_stop_is_closed(self):
        connection, transport = RCConnection(), FakeRM330()

        def slow_connect():
            connection._stop_event.set()         # stop() came and gave up waiting
            connection._usb, connection._active_transport = transport, 'usb'
            connection._connected = True
            return True

        connection._connect = slow_connect
        connection._run()
        self.assertFalse(transport.is_open or connection.connected)


if __name__ == '__main__':
    unittest.main()
