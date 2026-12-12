"""Frames a Goggles 2 actually sends and receives.

Every vector below came off a real pair over the DUML pipe: three from the
earlier notes of 2026-12-02 (firmware V01.14) and the rest from the
transcript of 2026-12-08 (firmware V01.05). The Wi-Fi network name was left
out of the vectors; it identifies the pair.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from duml.frame import decode, decode_stream, encode  # noqa: E402

VERSION_REQUEST = "550d04332abc01614000015424"
VERSION_REPLY = ("552c0436bc2a0161c0000100127a7639303020676c205665722e3035"
                 "006046000a6046000a010000c0008db7")
INJECT = "5528040d2a1b03614007081a270a746f756368202f646174612f656e61626c655f7576630a278bd2"
INJECT_REPLY = "550e04661b2a0361c0070800d2f8"
FLUSH = "551604fc2a1b046140070808270a73796e630a2730c7"
PERIODIC_PUSH = "550e04660e2af420000943034899"     # sent by the goggles on its own; never a reply
HEARTBEAT = "551304032a1c0000400000000020000000b5b2"
IDENTITY = "550e04662a3c01004000ff002b4b"
SIM_MODE = "551104922a1c0200400b1a010100009c1f"

ALL = [VERSION_REQUEST, VERSION_REPLY, INJECT, INJECT_REPLY, FLUSH, PERIODIC_PUSH,
       HEARTBEAT, IDENTITY, SIM_MODE]


def decoded(hex_text):
    wire = bytes.fromhex(hex_text)
    frame, used = decode(wire)
    assert used == len(wire)
    return frame


class CapturedFrameTests(unittest.TestCase):
    def test_version_request_goes_to_the_camera_module(self):
        f = decoded(VERSION_REQUEST)
        self.assertEqual((f.sender, f.receiver, f.seq), (0x2A, 0xBC, 0x6101))
        self.assertEqual((f.cmd_type, f.cmd_set, f.cmd_id), (0x40, 0x00, 0x01))
        self.assertEqual(f.payload, b"")

    def test_version_reply_carries_the_build(self):
        f = decoded(VERSION_REPLY)
        self.assertEqual((f.sender, f.receiver, f.seq), (0xBC, 0x2A, 0x6101))
        self.assertEqual((f.cmd_type, f.cmd_set, f.cmd_id), (0xC0, 0x00, 0x01))
        self.assertEqual(f.payload[0], 0)                 # status
        self.assertEqual(f.payload[19], 70)               # the V01.05 build
        self.assertIn(b"zv900 gl Ver.05", f.payload)

    def test_injection_is_a_network_name_write(self):
        f = decoded(INJECT)
        self.assertEqual((f.sender, f.receiver), (0x2A, 0x1B))     # PC to 27/0
        self.assertEqual((f.cmd_set, f.cmd_id), (0x07, 0x08))
        self.assertEqual(f.payload, b"\x1a'\ntouch /data/enable_uvc\n'")
        f = decoded(FLUSH)
        self.assertEqual(f.payload, b"\x08'\nsync\n'")

    def test_the_module_acknowledges_a_name_write(self):
        f = decoded(INJECT_REPLY)
        self.assertEqual((f.sender, f.receiver, f.seq), (0x1B, 0x2A, 0x6103))
        self.assertEqual((f.cmd_type, f.cmd_set, f.cmd_id), (0xC0, 0x07, 0x08))
        self.assertEqual(f.payload, b"\x00")

    def test_a_periodic_push_is_not_a_reply(self):
        f = decoded(PERIODIC_PUSH)
        self.assertEqual((f.sender, f.receiver, f.cmd_type), (0x0E, 0x2A, 0x00))
        self.assertEqual((f.cmd_set, f.cmd_id), (0x09, 0x43))

    def test_earlier_frames_from_the_notes(self):
        f = decoded(HEARTBEAT)                             # PC to 28/0
        self.assertEqual((f.sender, f.receiver, f.cmd_set, f.cmd_id), (0x2A, 0x1C, 0x00, 0x00))
        self.assertEqual(f.payload, bytes.fromhex("000020000000"))
        f = decoded(IDENTITY)                              # PC to 28/1
        self.assertEqual((f.sender, f.receiver, f.cmd_set, f.cmd_id), (0x2A, 0x3C, 0x00, 0xFF))
        self.assertEqual(f.payload, b"\x00")
        f = decoded(SIM_MODE)
        self.assertEqual((f.sender, f.receiver, f.cmd_set, f.cmd_id), (0x2A, 0x1C, 0x0B, 0x1A))
        self.assertEqual(f.payload, bytes.fromhex("01010000"))

    def test_every_captured_frame_reencodes_byte_for_byte(self):
        for hex_text in ALL:
            with self.subTest(hex_text[:16]):
                self.assertEqual(encode(decoded(hex_text)).hex(), hex_text)

    def test_a_corrupted_frame_is_rejected(self):
        bad = bytearray(bytes.fromhex(VERSION_REPLY))
        bad[14] ^= 0x01                                    # inside the payload
        with self.assertRaises(Exception):
            decode(bytes(bad))


class CapturedStreamTests(unittest.TestCase):
    def split(self, stream: bytes) -> list[str]:
        out = []
        while stream:
            frame, used = decode_stream(stream)
            out.append(encode(frame).hex())
            stream = stream[used:]
        return out

    def test_glued_traffic_splits_into_frames(self):
        # A periodic push and a reply that arrived in one USB packet, then a
        # request echoed back on a loopback cable.
        stream = bytes.fromhex(PERIODIC_PUSH + INJECT_REPLY + VERSION_REQUEST)
        self.assertEqual(self.split(stream), [PERIODIC_PUSH, INJECT_REPLY, VERSION_REQUEST])

    def test_garbage_before_a_frame_is_skipped(self):
        stream = bytes.fromhex("00ff7f" + INJECT_REPLY)
        frame, used = decode_stream(stream)
        self.assertEqual(encode(frame).hex(), INJECT_REPLY)
        self.assertEqual(used, len(stream))

    def test_half_a_frame_waits_for_the_rest(self):
        from duml.frame import NeedMoreData

        with self.assertRaises(NeedMoreData):
            decode_stream(bytes.fromhex(VERSION_REPLY)[:20])


if __name__ == "__main__":
    unittest.main()
