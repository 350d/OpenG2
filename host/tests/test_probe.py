"""probe.py against a stand-in for the goggles. No hardware, nothing sent."""

import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import probe  # noqa: E402
import transport  # noqa: E402
from duml.frame import Frame, decode, encode  # noqa: E402

MAIN_REPLY = bytes.fromhex("00127a7639303020676c205665722e3035006046000a6046000a010000c000")
DIGITS = b"0123456789012"                                         # made up for the test
# The shape the Goggles 2's Wi-Fi service answers with: the status byte, then
# text at once (its second byte is the character "0", not a length), 28 bytes.
WIFI_REPLY = b"\x000.00.09.29,-" + DIGITS + b"\x00\x00"
NAME = b"DJI-ZV901-4Z7QX2"                                     # made up for the test
OTHER, RADIO, LOG = 0x1F, 0x0E, 0x5D                           # 31/0, 14/0, 29/2


def version(name: bytes) -> bytes:
    return b"\x00" + bytes([len(name)]) + name


class FakeGoggles(transport.Transport):
    """Answers Get Version for some addresses, the name read, and nothing else.

    ``log_only_from_pc0`` are addresses that answer the PC address 10/0 only.
    ``pushes`` puts two unsolicited frames on the link before every reply, as
    a real goggles does while it runs. ``odd`` adds the two replies of the
    Goggles 2 that carry no name. ``off_sequence`` are addresses that answer
    with another sequence number than the request. ``die_after`` makes the
    link fail on the request after that many.
    """

    label = "fake goggles"

    def __init__(self, name=NAME, build=70, wifi_version=True, wifi_answers_name=True,
                 log_only_from_pc0=(LOG,), pushes=False, odd=False, off_sequence=(), die_after=0):
        self.name = name
        self.build = build
        self.wifi_version = wifi_version
        self.wifi_answers_name = wifi_answers_name
        self.only0 = set(log_only_from_pc0)
        self.pushes = pushes
        self.odd = odd
        self.off_sequence = set(off_sequence)
        self.die_after = die_after
        self.writes = []                   # frames received, in order
        self.wire = bytearray()

    def write(self, data: bytes, timeout_ms: int = 1000) -> int:
        frame, _ = decode(bytes(data))
        self.writes.append(frame)
        if self.die_after and len(self.writes) > self.die_after:
            raise transport.TransportError("bulk OUT 0x04 failed (-5): no such device")
        if self.pushes:
            self.wire += encode(Frame(RADIO, probe.PC, 0x0001, 0xC0, 0x09, 0x43, b"\x00\x01"))
            self.wire += encode(Frame(probe.MAIN[0], probe.PC, 0x0002, 0xC0, 0x00, 0x81, b"\x00"))
        kind = (frame.cmd_set, frame.cmd_id)
        payload = None
        if kind == (0x00, 0x01):
            a = frame.receiver
            if a == probe.MAIN[0]:
                payload = MAIN_REPLY[:19] + bytes([self.build]) + MAIN_REPLY[20:]
            elif a in (probe.MAIN[1], OTHER):
                payload = version(b"zv901 gl Ver.09")
            elif a == RADIO:
                payload = version(b"zv901 gl")
            elif a == probe.WIRELESS and self.wifi_version:
                payload = WIFI_REPLY
            elif a in self.only0 and frame.sender == probe.PC0:
                payload = version(b"log service")
            elif a == 0x5C and self.odd:            # 28/2 on the Goggles 2: not supported
                payload = b"\xe0"
            elif a == 0x9C and self.odd:            # 28/4 on the Goggles 2: 32 bytes, no name
                payload = b"\x00\x00" + bytes(range(30))
        elif kind == (0x07, 0x07) and self.wifi_answers_name:
            payload = b"\x00" + bytes([len(self.name)]) + self.name
        if payload is None:
            return len(data)
        seq = frame.seq + 1 if frame.receiver in self.off_sequence else frame.seq
        reply = Frame(frame.receiver, frame.sender, seq, 0xC0, frame.cmd_set, frame.cmd_id, payload)
        self.wire += encode(reply)
        return len(data)

    def read(self, timeout_ms: int = 100) -> bytes:
        out = bytes(self.wire)
        self.wire.clear()
        return out


SWEEP = [0x00, 0x0A, 0x0E, 0x1B, 0x1F, 0x2A, 0x3C, 0x42, 0x5D, 0x96, 0xBC, 0xFE]
         # a dozen addresses stand in for the 255 of a real run


class Clock:
    """A clock that moves a quarter second at every look, so waiting is free."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        self.now += 0.25
        return self.now


def run_probe(addresses=SWEEP, **fake_options):
    fake = FakeGoggles(**fake_options)
    out = io.StringIO()
    progress = []
    with mock.patch.object(probe.time, "monotonic", Clock()):
        probe.run(probe.Link(io.StringIO(), t=fake), out=lambda s: print(s, file=out),
                  progress=progress.append, window=0.4, addresses=addresses)
    return fake, out.getvalue(), progress


class MaskingTests(unittest.TestCase):
    def test_names_and_versions_stay_readable(self):
        for text in ("zv901 gl Ver.09", "E3T ZV901 AC", "WM150 GL", "0.00.09.29"):
            with self.subTest(text=text):
                self.assertEqual(probe.masked(text), text)

    def test_anything_that_could_be_a_serial_is_cut(self):
        self.assertIn("0.00.09.29,-[01…12, 13 characters]",
                      probe.masked("0.00.09.29,-" + DIGITS.decode()))
        self.assertNotIn(DIGITS.decode(), probe.masked("0.00.09.29,-" + DIGITS.decode()))
        self.assertIn("20 characters", probe.masked("sn ABCDEFGH12345678WXYZ end"))
        self.assertIn("14 characters", probe.masked("x" + DIGITS.decode()))
        self.assertEqual(probe.masked("letters only here"), "letters only here")
        self.assertEqual(probe.masked("0.00.09.29 1234567"), "0.00.09.29 1234567")   # short: kept


class HelperTests(unittest.TestCase):
    def test_the_version_block_is_read_as_on_the_goggles_2(self):
        self.assertEqual(probe.version_block(MAIN_REPLY), "10.00.70.96")

    def test_addresses_are_named_type_slash_index(self):
        self.assertEqual([probe.name_of(a) for a in (0xBC, 0x1B, 0x5D, 0x3C)],
                         ["28/5", "27/0", "29/2", "28/1"])


class ProbeTests(unittest.TestCase):
    def test_it_sends_reads_and_nothing_else(self):
        fake, _, _ = run_probe()
        kinds = {(f.cmd_set, f.cmd_id) for f in fake.writes}
        self.assertEqual(kinds, {(0x00, 0x01), (0x07, 0x07)})
        others = [f for f in fake.writes if (f.cmd_set, f.cmd_id) != (0x00, 0x01)]
        self.assertEqual([(f.sender, f.receiver, f.cmd_set, f.cmd_id) for f in others],
                         [(probe.PC, probe.WIRELESS, 0x07, 0x07)])

    def test_every_address_is_asked_once_from_each_pc_address(self):
        fake, _, _ = run_probe()
        asked = {probe.PC: [], probe.PC0: []}
        for f in fake.writes[2:-1]:
            self.assertEqual((f.cmd_set, f.cmd_id), (0x00, 0x01))
            asked[f.sender].append(f.receiver)
        self.assertEqual(asked[probe.PC], SWEEP)
        self.assertEqual(asked[probe.PC0], SWEEP)
        self.assertEqual(len(fake.writes), 2 + 2 * len(SWEEP) + 1)

    def test_the_default_sweep_is_every_address_but_the_broadcast_one(self):
        import inspect
        default = inspect.signature(probe.run).parameters["addresses"].default
        self.assertEqual(list(default), list(range(0, 0xFF)))

    def test_the_report_lists_what_answered_from_where(self):
        _, text, _ = run_probe()
        self.assertIn("Modules that answer Get Version from 10/1: 5", text)
        self.assertIn("Modules that answer Get Version from 10/0: 6", text)
        self.assertIn("Answering 10/0 only: 29/2", text)
        self.assertIn("Answering 10/1 only: none", text)
        self.assertIn("Log service 29/2: from 10/1 no reply, from 10/0 answers", text)
        self.assertIn("answers: zv901 gl Ver.09  (17 bytes)", text)
        self.assertIn("version block, read as on the Goggles 2: 10.00.70.96", text)
        self.assertIn("build field (reply byte 19): 70  = Goggles 2 V01.05", text)

    def test_a_build_that_is_not_a_goggles_2_one_is_said_to_be_one(self):
        _, text, _ = run_probe(build=9)
        self.assertIn("build field (reply byte 19): 9  = not a Goggles 2 build", text)

    def test_the_network_name_never_reaches_the_report(self):
        _, text, _ = run_probe()
        self.assertNotIn(NAME.decode(), text)
        self.assertNotIn(NAME.hex(), text)
        self.assertIn(f"the name is {len(NAME)} bytes. It is not printed.", text)
        self.assertIn("It contains no quote and no line break.", text)

    def test_the_digit_string_in_the_wifi_version_reply_is_cut(self):
        _, text, _ = run_probe()
        self.assertNotIn(DIGITS.decode(), text)
        self.assertIn("27/0  answers: 0.00.09.29,-[01…12, 13 characters]  (28 bytes)", text)

    def test_a_silent_wifi_service_is_reported_as_such(self):
        fake, text, _ = run_probe(wifi_version=False, wifi_answers_name=False)
        self.assertIn("Modules that answer Get Version from 10/1: 4", text)
        self.assertIn("Wi-Fi service 27/0: one read of the network name (07/07)\n  no reply", text)
        self.assertEqual(len(fake.writes), 2 + 2 * len(SWEEP) + 1)

    def test_a_name_with_a_quote_in_it_is_reported_without_being_shown(self):
        _, text, _ = run_probe(name=b"it's mine")
        self.assertNotIn("mine", text)
        self.assertIn("It contains a quote or a line break.", text)

    def test_progress_is_reported_during_the_sweeps(self):
        _, _, progress = run_probe(range(0, 70))
        self.assertEqual(progress, ["sweep from 10/1: 32 of 70 addresses",
                                    "sweep from 10/1: 64 of 70 addresses",
                                    "sweep from 10/0: 32 of 70 addresses",
                                    "sweep from 10/0: 64 of 70 addresses"])

    def test_unsolicited_pushes_are_not_taken_for_replies(self):
        plain, text, _ = run_probe()
        busy, text_with_pushes, _ = run_probe(pushes=True)
        self.assertEqual(text_with_pushes, text)
        self.assertEqual(len(busy.writes), len(plain.writes))

    def test_replies_that_are_not_names_are_described_not_shown(self):
        _, text, _ = run_probe(SWEEP + [0x5C, 0x9C], odd=True)
        self.assertIn("28/2  answers with status 0xe0, 1 bytes", text)
        self.assertIn("28/4  answers, with no name  (32 bytes)", text)
        self.assertIn("Modules that answer Get Version from 10/1: 7", text)

    def test_a_reply_with_another_sequence_number_is_not_taken_for_the_reply(self):
        _, text, _ = run_probe(off_sequence=(RADIO,))
        self.assertIn("Modules that answer Get Version from 10/1: 4", text)
        self.assertNotIn("  14/0  answers", text)
        self.assertIn("Replies with another sequence number than their request: 2 (not counted)", text)


class MainTests(unittest.TestCase):
    """main(): what it writes, and what it does when a run does not finish."""

    def run_main(self, fake=None, argv=("--send", "--yes"), error=None, busy=()):
        folder = tempfile.mkdtemp()
        out = io.StringIO()
        find = mock.Mock(side_effect=error) if error else mock.Mock(return_value=fake)
        with mock.patch.object(probe, "HERE", folder), \
                mock.patch.object(probe.transport, "find", find), \
                mock.patch.object(probe, "assistant_running", return_value=list(busy)), \
                mock.patch.object(sys, "argv", ["probe.py", *argv]), \
                mock.patch("sys.stdout", out), \
                mock.patch.object(probe.time, "monotonic", Clock()):
            code = probe.main()
        reports = []
        for n in os.listdir(folder):
            if n.startswith("probe-report-"):
                with open(os.path.join(folder, n), encoding="utf-8") as fh:
                    reports.append(fh.read())
        return code, out.getvalue(), reports, find

    def test_a_whole_run_writes_a_report_without_the_name(self):
        code, text, reports, find = self.run_main(FakeGoggles(pushes=True))
        self.assertEqual(code, 0)
        self.assertEqual(find.call_count, 1)
        self.assertEqual(len(reports), 1)
        self.assertIn("Modules that answer Get Version from 10/1: 5", reports[0])
        self.assertIn("28/5  answers: zv900 gl Ver.05  (31 bytes)", reports[0])
        self.assertNotIn(NAME.decode(), reports[0])
        self.assertNotIn("cut short", reports[0])
        self.assertNotIn(NAME.decode(), text)
        self.assertIn("report:", text)

    def test_when_the_link_dies_the_report_keeps_what_was_found(self):
        # main() uses the full sweep: its first sixteen addresses are 0x00 to 0x0f,
        # and of those only 14/0 answers. The link fails on the next request.
        fake = FakeGoggles(die_after=2 + 16)
        code, text, reports, _ = self.run_main(fake)
        self.assertEqual(code, 4)
        self.assertEqual(len(reports), 1)
        self.assertIn("28/5  answers: zv900 gl Ver.05  (31 bytes)", reports[0])
        self.assertIn("Modules that answer Get Version from 10/1: 1", reports[0])
        self.assertIn("  14/0  answers: zv901 gl  (10 bytes)", reports[0])
        self.assertIn("The sweeps were cut short: 16 of 255 addresses asked from 10/1, 0 of 255 from 10/0.",
                      reports[0])
        self.assertIn("stopped: bulk OUT 0x04 failed", reports[0])
        self.assertIn("stopped: bulk OUT 0x04 failed", text)
        self.assertEqual(len(fake.writes), 2 + 16 + 1)     # the request that failed counts too

    def test_a_missing_driver_library_is_explained(self):
        code, text, reports, _ = self.run_main(error=OSError(193, "not a valid Win32 application"))
        self.assertEqual(code, 4)
        self.assertIn("64-bit Python", text)
        self.assertIn("DJI Assistant 2", text)
        self.assertEqual(reports, [])

    def test_a_request_the_goggles_do_not_take_gets_a_hint(self):
        # what the owner's own unit answered in its first second after a boot
        error = transport.TransportError("bulk OUT 0x04 failed (-116): libusb0-dll:err timeout error")
        code, text, reports, _ = self.run_main(error=error)
        self.assertEqual(code, 4)
        self.assertIn("stopped: bulk OUT 0x04 failed", text)
        self.assertIn("did not take a request", text)

    def test_without_yes_it_sends_nothing(self):
        for argv in ((), ("--send",), ("--yes",)):
            with self.subTest(argv=argv):
                code, text, reports, find = self.run_main(argv=argv)
                self.assertEqual(code, 0)
                find.assert_not_called()
                self.assertIn("dry run", text)
                self.assertEqual(reports, [])

    def test_it_refuses_while_dji_assistant_runs(self):
        code, text, reports, find = self.run_main(busy=("dji assistant 2",))
        self.assertEqual(code, 2)
        find.assert_not_called()
        self.assertIn("refusing", text)


if __name__ == "__main__":
    unittest.main()
