"""Descriptor parsing and the driver record layout. No USB traffic."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ctypes  # noqa: E402
import transport  # noqa: E402


def config_descriptor(interfaces):
    """Assemble a configuration descriptor from (number, class triplet, endpoints)."""
    body = bytearray()
    for number, (cls, sub, proto), endpoints in interfaces:
        body += bytes([9, 0x04, number, 0, len(endpoints), cls, sub, proto, 0])
        for address, size in endpoints:
            body += bytes([7, 0x05, address, 2, size & 0xFF, size >> 8, 0])   # bulk
    total = 9 + len(body)
    return bytes([9, 0x02, total & 0xFF, total >> 8, len(interfaces), 1, 0, 0xC0, 0x50]) + body


def goggle_like_config(adb_on_interface_1=False, pipe_endpoints=((0x04, 512), (0x85, 512))):
    """The 2ca3:0020 layout: RNDIS, its data interface, mass storage, five vendor
    interfaces. The vendor interfaces use OUT 0x0n / IN 0x8(n+1), as the pair does."""
    ethernet = ((0x81, 64), (0x02, 64), (0x83, 64))
    interfaces = [
        (0, (0xE0, 0x01, 0x03), ethernet),
        (1, (0xFF, 0x42, 0x01) if adb_on_interface_1 else (0x0A, 0x00, 0x00), ethernet[1:]),
        (2, (0x08, 0x06, 0x50), ((0x81, 512), (0x02, 512))),
    ]
    for number in range(3, 8):
        endpoints = pipe_endpoints if number == transport.IFACE_DUML else \
            ((number, 512), (0x81 + number, 512))
        interfaces.append((number, (0xFF, 0x43, 0x01), endpoints))
    return config_descriptor(interfaces)


class ParseTests(unittest.TestCase):
    def test_every_interface_and_endpoint_is_found(self):
        found = transport.parse_interfaces(goggle_like_config())
        self.assertEqual([i["number"] for i in found], list(range(8)))
        self.assertEqual(found[4]["class"], (0xFF, 0x43, 0x01))
        self.assertEqual(sorted(found[4]["endpoints"]), [(0x04, 512, 2), (0x85, 512, 2)])

    def test_exactly_one_interface_is_the_duml_pipe(self):
        pipes = [i["number"] for i in transport.parse_interfaces(goggle_like_config())
                 if transport.is_duml_pipe(i)]
        self.assertEqual(pipes, [transport.IFACE_DUML])

    def test_an_adb_interface_is_not_the_pipe(self):
        # The 2ca3:0021 diagnostic mode presents an ADB interface (ff/42/01).
        found = transport.parse_interfaces(goggle_like_config(adb_on_interface_1=True))
        self.assertEqual(found[1]["class"], (0xFF, 0x42, 0x01))
        self.assertFalse(transport.is_duml_pipe(found[1]))
        self.assertTrue(transport.is_duml_pipe(found[4]))

    def test_mismatched_packet_sizes_are_not_the_pipe(self):
        found = transport.parse_interfaces(
            goggle_like_config(pipe_endpoints=((0x04, 512), (0x85, 64))))
        self.assertFalse(any(transport.is_duml_pipe(i) for i in found))

    def test_wrong_interface_number_is_not_the_pipe(self):
        found = transport.parse_interfaces(
            goggle_like_config(pipe_endpoints=((0x03, 512), (0x84, 512))))
        self.assertFalse(any(transport.is_duml_pipe(i) for i in found))

    def test_truncated_input_stops_cleanly(self):
        config = goggle_like_config()
        self.assertEqual(len(transport.parse_interfaces(config[:-4])), 8)
        self.assertEqual(transport.parse_interfaces(b""), [])
        self.assertEqual(transport.parse_interfaces(b"\x01\x04\x09"), [])


class DriverRecordTests(unittest.TestCase):
    def test_the_record_layout_the_windows_library_expects(self):
        # DJI's libusb-win32 build has a 512-byte location string after the file
        # name. Every field after it moves by 512 from the stock layout.
        self.assertEqual(transport._DjiUsbDevice.filename.offset, 16)
        self.assertEqual(transport._DjiUsbDevice.location.offset, 528)
        self.assertEqual(transport._DjiUsbDevice.descriptor.offset, 1048)
        self.assertEqual(ctypes.sizeof(transport._DjiUsbDevice), 1092)
        self.assertEqual(ctypes.sizeof(transport._UsbDeviceDescriptor), 18)


if __name__ == "__main__":
    unittest.main()
