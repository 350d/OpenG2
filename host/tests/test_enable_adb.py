"""enable_adb.py against a stand-in for the goggles. No hardware, nothing sent."""

import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import enable_adb  # noqa: E402
import transport  # noqa: E402
from duml.frame import Frame, decode, encode  # noqa: E402

VERSION_REPLY = ("00127a7639303020676c205665722e3035006046000a6046000a010000c000")
ORIGINAL_NAME = b"DJI-ZV900-0000"          # made up for the test
NO_PAUSE = lambda seconds: None            # noqa: E731


class FakeGoggles(transport.Transport):
    """Answers the way a V01.05 pair does, and keeps what it was given.

    ``build`` is the byte of the version reply that names the firmware.
    ``keep_last_write`` off models a pair that refuses to take the name back.
    ``pushes`` are sent unsolicited before each reply, like live traffic.
    """

    label = "fake goggles"

    def __init__(self, build=70, name=ORIGINAL_NAME, keep_last_write=True, pushes=(),
                 answer=True):
        self.build = build
        self.name = name
        self.keep_last_write = keep_last_write
        self.pushes = [encode(p) for p in pushes]
        self.answer = answer
        self.writes = []                   # frames received, in order
        self.wire = bytearray()

    def write(self, data: bytes, timeout_ms: int = 1000) -> int:
        frame, _ = decode(bytes(data))
        self.writes.append(frame)
        if (frame.cmd_set, frame.cmd_id) == (0x07, 0x08):
            name = frame.payload[1:]
            if self.keep_last_write or len(self.writes) < 5:
                self.name = name
        if not self.answer:
            return len(data)
        if (frame.cmd_set, frame.cmd_id) == (0x00, 0x01):
            payload = bytes.fromhex(VERSION_REPLY)
            payload = payload[:19] + bytes([self.build]) + payload[20:]
        elif (frame.cmd_set, frame.cmd_id) == (0x07, 0x07):
            payload = b"\x00" + bytes([len(self.name)]) + self.name
        else:
            payload = b"\x00"
        reply = Frame(frame.receiver, frame.sender, frame.seq, 0xC0, frame.cmd_set, frame.cmd_id,
                      payload)
        self.wire += b"".join(self.pushes) + encode(reply)
        return len(data)

    def read(self, timeout_ms: int = 100) -> bytes:
        out = bytes(self.wire)
        self.wire.clear()
        return out


def procedure(**fake_options):
    fake = FakeGoggles(**fake_options)
    log = io.StringIO()
    out = io.StringIO()
    code = enable_adb.run(enable_adb.Link(log, t=fake), out=lambda s: print(s, file=out),
                          pause=NO_PAUSE)
    return fake, code, out.getvalue()


class PayloadTests(unittest.TestCase):
    def test_the_names_are_the_published_ones_in_the_published_order(self):
        self.assertEqual([name for _, name, _ in enable_adb.STEPS],
                         [b"'\ntouch /data/enable_uvc\n'", b"'\nsync\n'"])

    def test_a_write_is_length_then_name(self):
        fake = FakeGoggles()
        link = enable_adb.Link(io.StringIO(), t=fake)
        enable_adb.write_name(link, b"abc")
        self.assertEqual(fake.writes[0].payload, b"\x03abc")
        self.assertEqual((fake.writes[0].sender, fake.writes[0].receiver), (0x2A, 0x1B))

    def test_names_that_cannot_be_restored_are_refused(self):
        for name in (b"", b"a'b", b"a\nb", b"a\rb", b"x" * 33):
            with self.subTest(name=name):
                self.assertFalse(enable_adb.safe_name(name))
        self.assertTrue(enable_adb.safe_name(ORIGINAL_NAME))


class ProcedureTests(unittest.TestCase):
    def test_on_v01_05_it_sends_six_frames_and_leaves_the_name_as_it_was(self):
        fake, code, text = procedure()
        self.assertEqual(code, 0)
        self.assertEqual([(f.receiver, f.cmd_set, f.cmd_id) for f in fake.writes],
                         [(0xBC, 0x00, 0x01), (0x1B, 0x07, 0x07), (0x1B, 0x07, 0x08),
                          (0x1B, 0x07, 0x08), (0x1B, 0x07, 0x08), (0x1B, 0x07, 0x07)])
        writes = [f.payload for f in fake.writes if (f.cmd_set, f.cmd_id) == (0x07, 0x08)]
        self.assertEqual(writes, [b"\x1a'\ntouch /data/enable_uvc\n'", b"\x08'\nsync\n'",
                                  b"\x0e" + ORIGINAL_NAME])
        self.assertEqual(fake.name, ORIGINAL_NAME)
        self.assertIn("restored and confirmed", text)

    def test_later_firmware_gets_no_write(self):
        fake, code, _ = procedure(build=81)
        self.assertEqual(code, 3)
        self.assertEqual([(f.cmd_set, f.cmd_id) for f in fake.writes], [(0x00, 0x01)])

    def test_an_odd_network_name_gets_no_write(self):
        fake, code, _ = procedure(name=b"it's mine")
        self.assertEqual(code, 3)
        self.assertEqual([(f.cmd_set, f.cmd_id) for f in fake.writes],
                         [(0x00, 0x01), (0x07, 0x07)])

    def test_silent_goggles_stop_it_before_any_write(self):
        with self.assertRaises(enable_adb.ProcedureError):
            procedure(answer=False)

    def test_a_name_that_did_not_go_back_is_reported_with_what_it_should_be(self):
        _, code, text = procedure(keep_last_write=False)
        self.assertEqual(code, 0)
        self.assertIn("WARNING", text)
        self.assertIn(repr(ORIGINAL_NAME.decode()), text)
        self.assertNotIn("restored and confirmed", text)

    def test_live_traffic_between_replies_is_ignored(self):
        pushes = [Frame(0x0E, 0x2A, 0x20F4, 0x00, 0x09, 0x43, b"\x03"),
                  Frame(0xBC, 0x2A, 0x39A8, 0x40, 0x00, 0x81, b"\x00" * 8)]
        fake, code, text = procedure(pushes=pushes)
        self.assertEqual(code, 0)
        self.assertIn("restored and confirmed", text)


if __name__ == "__main__":
    unittest.main()
