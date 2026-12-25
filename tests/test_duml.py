"""DUML packets: checksums, framing, stick and calibration parsing."""
import struct
import unittest

from src import duml

# Calibration read from a real RM330 (see parse_calibration)
RM330_CALIBRATION = [
    (491, 2039, 3698), (398, 2004, 3615), (479, 2057, 3670),
    (446, 1984, 3636), (509, 2247, 3612), (477, 2187, 3621),
]
CENTERS = [c for _, c, _ in RM330_CALIBRATION]


def response(cmd_id: int, payload: bytes) -> bytes:
    """A reply as the controller would send it (addresses swapped, ack bit set)."""
    return duml.build_packet(0x06, 0x0A, 0x80, 0x06, cmd_id, payload)


def raw_response(counts) -> bytes:
    return response(duml.CMD_ID_RAW_STICKS,
                    b'\x00' + struct.pack(f'<{len(counts)}H', *counts))


def calibration_response(triples) -> bytes:
    flat = [v for t in triples for v in t]
    return response(duml.CMD_ID_STICK_CALIBRATION,
                    b'\x00' + struct.pack(f'<{len(flat)}H', *flat))


def scaled_response(length: int, channels, buttons: int = 0) -> bytes:
    """A 0x01 reply in the 38-byte (RC-N1) or 32-byte (RM330) layout."""
    header = {38: b'\x00', 32: b''}[length] + bytes([buttons])
    body = b''.join(struct.pack('<HB', v, 0) for v in channels)
    payload = (header + body).ljust(length - 13, b'\x00')
    packet = response(duml.CMD_ID_READ_STICKS, payload)
    assert len(packet) == length
    return packet


def bitwise_crc(data: bytes, crc: int, poly: int) -> int:
    """Reflected CRC computed without the lookup tables."""
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ poly if crc & 1 else crc >> 1
    return crc


class Checksums(unittest.TestCase):
    def test_tables_match_the_polynomials(self):
        every_byte = bytes(range(256))
        self.assertEqual(duml.calc_crc8(every_byte, 256),
                         bitwise_crc(every_byte, 0x77, 0x8C))
        self.assertEqual(duml.calc_crc16(every_byte, 256),
                         bitwise_crc(every_byte, 0x3692, 0x8408))
        for i in range(256):
            self.assertEqual(duml.CRC8_TABLE[i], bitwise_crc(bytes([i]), 0, 0x8C))
            self.assertEqual(duml.CRC16_TABLE[i], bitwise_crc(bytes([i]), 0, 0x8408))

    def test_request_layout(self):
        packet = duml.build_read_sticks()
        # 55 0d 04 33 is how every 13-byte DUML v1 packet starts
        self.assertEqual(packet[:4].hex(), '550d0433')
        self.assertEqual(packet[4:11].hex(), '0a06eb34400601')
        self.assertEqual(struct.unpack('<H', packet[-2:])[0],
                         bitwise_crc(packet[:-2], 0x3692, 0x8408))
        self.assertEqual(duml.build_enable_simulator()[11:-2], b'\x01')

    def test_oversized_packet_is_refused(self):
        with self.assertRaises(ValueError):
            duml.build_packet(1, 2, 3, 4, 5, bytes(1011))


class Framing(unittest.TestCase):
    def setUp(self):
        self.a = raw_response([1, 2, 3])
        self.b = duml.build_read_sticks()

    def test_several_packets_in_one_read(self):
        self.assertEqual(duml.extract_all_packets_from_bytes(self.a + self.b),
                         [self.a, self.b])

    def test_leading_noise_and_truncated_tail(self):
        data = b'\x00\xff\x12' + self.a + self.b[:-4]
        self.assertEqual(duml.extract_all_packets_from_bytes(data), [self.a])
        self.assertEqual(duml.extract_packet_from_bytes(data), self.a)

    def test_nothing_usable(self):
        for data in (b'', b'\x55', b'\x55\x0d', b'\x00' * 40, b'\x55\x01\x04' * 5):
            self.assertEqual(duml.extract_all_packets_from_bytes(data), [])
            self.assertIsNone(duml.extract_packet_from_bytes(data))

    def test_serial_reader(self):
        import io
        stream = io.BytesIO(b'\x00' + self.a + self.b[:6])
        self.assertIsNone(duml.read_packet(stream))      # noise byte
        self.assertEqual(duml.read_packet(stream), self.a)
        self.assertIsNone(duml.read_packet(stream))      # cut off mid-packet
        self.assertIsNone(duml.read_packet(stream))      # end of stream


class ScaledSticks(unittest.TestCase):
    CHANNELS = [400, 500, 600, 700, 800, 900]

    def check(self, data, scroll):
        self.assertEqual(
            [data[k] for k in ('right_h', 'right_v', 'left_v', 'left_h', 'camera', 'scroll')],
            [400, 500, 600, 700, 800, scroll])

    def test_both_layouts(self):
        for length in (38, 32):
            with self.subTest(length=length):
                packet = scaled_response(length, self.CHANNELS)
                self.check(duml.parse_stick_data(packet), 900)
                self.check(duml.parse_stick_data(packet, f'{length}-byte'), 900)

    def test_buttons(self):
        names = ('c1', 'c2', 'photo', 'video', 'fn')
        for bit, name in enumerate(names):
            data = duml.parse_stick_data(scaled_response(32, self.CHANNELS, 1 << bit))
            self.assertEqual([n for n in names if data[n]], [name])

    def test_unknown_length(self):
        self.assertIsNone(duml.parse_stick_data(bytes(20)))
        self.assertIsNone(duml.parse_stick_data(bytes(20), '38-byte'))
        self.assertIsNone(duml.parse_stick_data(bytes(20), '32-byte'))


class RawSticks(unittest.TestCase):
    def test_round_trip(self):
        self.assertEqual(duml.parse_raw_sticks(raw_response(CENTERS)), CENTERS)
        self.assertEqual(duml.parse_calibration(calibration_response(RM330_CALIBRATION)),
                         RM330_CALIBRATION)

    def test_requests_and_other_commands_are_ignored(self):
        self.assertIsNone(duml.parse_raw_sticks(duml.build_read_raw_sticks()))
        self.assertIsNone(duml.parse_raw_sticks(calibration_response(RM330_CALIBRATION)))
        self.assertIsNone(duml.parse_calibration(raw_response(CENTERS)))
        self.assertIsNone(duml.parse_raw_sticks(b'\x55'))

    def test_centre_and_extremes(self):
        rest = duml.raw_channels_to_sticks(CENTERS, RM330_CALIBRATION)
        self.assertEqual(set(rest.values()), {1024})
        low = duml.raw_channels_to_sticks([t[0] for t in RM330_CALIBRATION], RM330_CALIBRATION)
        high = duml.raw_channels_to_sticks([t[2] for t in RM330_CALIBRATION], RM330_CALIBRATION)
        for name in duml.RAW_CHANNEL_ORDER:
            inverted = name in duml.RAW_INVERTED_CHANNELS
            self.assertEqual(low[name], 1684 if inverted else 364, name)
            self.assertEqual(high[name], 364 if inverted else 1684, name)

    def test_measured_directions(self):
        """Up and right are positive on both sticks (deltas measured on an RM330)."""
        for channel, delta, name in ((2, -1553, 'left_v'), (3, -759, 'left_h'),
                                     (1, 665, 'right_v'), (0, 975, 'right_h')):
            counts = list(CENTERS)
            counts[channel] += delta
            sticks = duml.raw_channels_to_sticks(counts, RM330_CALIBRATION)
            self.assertGreater(sticks.pop(name), 1024, name)
            self.assertEqual(set(sticks.values()), {1024}, name)

    def test_out_of_range_counts_are_clamped(self):
        sticks = duml.raw_channels_to_sticks([0, 4095, 0, 4095], RM330_CALIBRATION)
        self.assertEqual(sticks, {'right_h': 364, 'right_v': 1684,
                                  'left_v': 1684, 'left_h': 364})
        self.assertEqual(duml.raw_channels_to_sticks([2048])['right_h'], 1024)

    def test_bad_triple_does_not_shift_the_other_channels(self):
        broken = list(RM330_CALIBRATION)
        broken[1] = (0, 0, 0)
        parsed = duml.parse_calibration(calibration_response(broken))
        self.assertEqual(parsed, [t if i != 1 else None
                                  for i, t in enumerate(RM330_CALIBRATION)])
        sticks = duml.raw_channels_to_sticks(CENTERS, parsed)
        del sticks['right_v']
        self.assertEqual(set(sticks.values()), {1024})

    def test_all_bad_calibration(self):
        self.assertIsNone(duml.parse_calibration(calibration_response([(0, 0, 0)] * 6)))


if __name__ == '__main__':
    unittest.main()
