"""Telling the controllers apart."""
import unittest
from types import SimpleNamespace
from unittest import mock

from src import controllers
from src.rc_connection import serial_model
from src.usb_transport import DJI_PRODUCT_IDS


class Identify(unittest.TestCase):
    def test_names(self):
        for name, kind in (
                ('DJI RC (RM330)', 'rc'), ('USB:DJI RC (RM330)', 'rc'), ('DJI_RC', 'rc'), ('rm330', 'rc'),
                ('DJI RC 2', 'rc2'), ('rc331', 'rc2'), ('DJI_RC_2', 'rc2'), ('DJI RC Pro', 'rc_pro'),
                ('DJI_RC_Pro_Enterprise', 'rc_pro'), ('rm510', 'rc_pro'), ('DJI RC Pro 2', 'rc_pro2'),
                ('DJI RC-N1 / RC231', 'rc_n'), ('DJI RC231', 'rc_n'), ('DJI RC-N3', 'rc_n'),
                ('DJI RC Motion', None), ('Pixel 7', None), ('DJI Controller (ADB)', None),
                ('Custom Device (PID:0x1234)', None), ('', None)):
            with self.subTest(name=name):
                self.assertEqual(controllers.identify(name), kind)

    def test_known_usb_ids(self):
        unknown = [name for name in DJI_PRODUCT_IDS.values()
                   if not controllers.identify(name) and 'Custom' not in name]
        self.assertEqual(unknown, ['DJI RC Motion'])

    def test_serial_ports(self):
        port = lambda **values: SimpleNamespace(**{'vid': None, 'pid': None, 'description': None} | values)  # noqa: E731
        self.assertEqual(controllers.identify(serial_model(port(vid=0x2CA3, pid=0x1023))), 'rc')
        self.assertEqual(controllers.identify(serial_model(
            port(vid=0x2CA3, pid=0x1020, description='DJI USB VCOM For Protocol (COM5)'))), 'rc_n')
        self.assertEqual(serial_model(port(description='USB Serial Port')), '')
        self.assertEqual(serial_model(port(description='DJI RC-N2 (COM5)')), 'DJI RC-N2')
        with mock.patch.dict(DJI_PRODUCT_IDS, {0x1234: 'Custom Device (PID:0x1234)'}):
            self.assertEqual(serial_model(port(
                vid=0x2CA3, pid=0x1234, description='DJI USB VCOM For Protocol (COM5)')), 'DJI RC-N1')


if __name__ == '__main__':
    unittest.main()
