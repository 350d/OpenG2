#!/usr/bin/env python3
"""probe.py: read-only questions to a DJI goggles on USB.

For a DJI Goggles Integra or Goggles 2 that is on, in its normal state, and
connected by USB. Before anyone tries to get a root shell on a model this has
not been done on, three things have to be known: which firmware it runs, which
services answer over USB, and whether the Wi-Fi service answers at all. This
reads them. It changes nothing on the goggles.

It sends reads and nothing else:

  1. Get Version (00/01) to the main processor's two addresses;
  2. Get Version (00/01) to every other module address, once from the PC
     address 10/1 and once from 10/0 (on other models the log service answers
     the second one only);
  3. one read of the Wi-Fi network name (07/07) from the Wi-Fi service (27/0).

Get Version is what DJI Assistant 2 sends when it connects. No name is
written, no file is touched, no setting changes.

The report holds no identifier of the unit: the network name is not printed,
only whether the service answered and how long the name is, and every long
run of letters and digits in a version reply is cut to its ends. The byte
transcript under logs/ does hold the name and the full replies. Keep it, and
do not send it.

Dry run by default. --send --yes transmits.

    python probe.py
    python probe.py --send --yes
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import transport  # noqa: E402
from duml.frame import CMD_TYPE_ACK, Frame, decode_stream, encode  # noqa: E402

PC = 0x2A                   # PC address 10/1, the one DJI Assistant uses
PC0 = 0x0A                  # PC address 10/0
MAIN = (0xBC, 0x3C)         # 28/5 and 28/1: the main processor
WIRELESS = 0x1B             # 27/0, the Wi-Fi service
LOG_SERVICE = 0x5D          # 29/2

GET_VERSION = (0x00, 0x01)
GET_SSID = (0x07, 0x07)

# Periodic traffic from the goggles that is never a reply: 00/81 and 09/43.
IGNORE = {(0x00, 0x81), (0x09, 0x43)}

# Builds of the Goggles 2, from GxVRX: the byte of the version reply that
# names the firmware. An Integra has its own numbers.
KNOWN_BUILDS = {70: "Goggles 2 V01.05", 81: "Goggles 2 V01.14"}
MINOR_OFFSET = 19

TOKEN = re.compile(r"[0-9A-Za-z]{8,}")


def name_of(address: int) -> str:
    """A module address as type/index."""
    return f"{address & 0x1F}/{(address >> 5) & 7}"


def masked(text: str) -> str:
    """The text with anything cut that could be a serial or an address.

    What a service puts into a version reply is not known before the first
    run on a model. On the Goggles 2 the Wi-Fi service's reply carries its
    build time, a constant of the program; on a model not read yet it could
    be the unit's serial or address. So every run of eight or more letters
    and digits that contains a digit is cut to its ends.
    """
    pieces = []
    last = 0
    for m in TOKEN.finditer(text):
        pieces.append(text[last:m.start()])
        t = m.group(0)
        if any(c.isdigit() for c in t):
            pieces.append(f"[{t[:2]}…{t[-2:]}, {len(t)} characters]")
        else:
            pieces.append(t)
        last = m.end()
    pieces.append(text[last:])
    return "".join(pieces)


class ProcedureError(RuntimeError):
    pass


def assistant_running() -> list[str]:
    """Names of DJI Assistant processes, if any. They hold interface 4."""
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True,
                             text=True, timeout=15).stdout
    except Exception as exc:  # noqa: BLE001
        return [f"cannot list processes ({exc})"]
    names = []
    for line in out.splitlines():
        first = line.split('","')[0].strip('"').lower()
        if first.startswith(("dji", "djiservice")):
            names.append(first)
    return names


class Link:
    """Request/reply on the DUML pipe, with a byte transcript."""

    def __init__(self, transcript, t: transport.Transport | None = None) -> None:
        self.t = t or transport.find()
        self.buf = bytearray()
        self.seq = 0x6100
        self.log = transcript
        self.off_sequence = 0      # replies with another sequence number than their request

    def frames(self, seconds: float):
        deadline = time.monotonic() + seconds
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return
            chunk = self.t.read(max(20, min(500, int(left * 1000))))
            if not chunk:
                continue
            self.log.write(f"RX {chunk.hex()}\n")
            self.buf += chunk
            while True:
                try:
                    frame, used = decode_stream(bytes(self.buf))
                except Exception:
                    break
                del self.buf[:used]
                yield frame

    def request(self, sender: int, receiver: int, command: tuple[int, int],
                payload: bytes = b"", window: float = 2.0):
        """Send one request and return (reply or None, other frames seen).

        A reply is a frame of the same command, from the receiver, with the
        request's sequence number; that is how every reply of a Goggles 2 is
        made. A frame of that command from that sender with another number is
        counted in ``off_sequence`` and not taken for the reply.
        """
        self.seq = (self.seq + 1) & 0xFFFF
        req = Frame(sender, receiver, self.seq, CMD_TYPE_ACK, command[0], command[1], payload)
        wire = encode(req)
        self.t.write(wire)
        self.log.write(f"TX {wire.hex()}\n")
        self.log.flush()
        others = 0
        for frame in self.frames(window):
            if (frame.cmd_set, frame.cmd_id) in IGNORE:
                continue
            if (frame.cmd_set, frame.cmd_id) == command and frame.sender == receiver:
                if frame.seq == req.seq:
                    return frame, others
                self.off_sequence += 1
                continue
            others += 1
        return None, others

    def close(self) -> None:
        self.t.close()


def version_block(payload: bytes) -> str | None:
    """The four bytes after the name, as on the Goggles 2: 96, 70, 0, 10 is 10.00.70.96."""
    if len(payload) < 22:
        return None
    a, b, c, d = payload[18:22]
    if not (a and b and d):
        return None
    return f"{d}.{c:02d}.{b:02d}.{a:02d}"


def describe(payload: bytes) -> str:
    """What a module said, without anything that could identify the unit."""
    if not payload:
        return "answers with an empty payload"
    if payload[0] != 0:
        return f"answers with status {payload[0]:#04x}, {len(payload)} bytes"
    length = payload[1] if len(payload) > 1 else 0
    if 2 + length <= len(payload):
        raw = payload[2:2 + length]
    else:
        raw = payload[1:]      # not the usual form: the Wi-Fi service of the Goggles 2 answers so
    text = raw.split(b"\x00", 1)[0].decode("ascii", "replace")
    shown = f"answers: {masked(text)}" if text else "answers, with no name"
    return f"{shown}  ({len(payload)} bytes)"


def run(link: Link, out=print, progress=None, window: float = 0.4,
        addresses=range(0, 0xFF), report: list[str] | None = None) -> list[str]:
    """The probe on an open link. Returns the lines of the report.

    ``addresses`` is which module addresses the two sweeps ask; the default
    is every one except the broadcast address. ``report`` is the list the
    lines go into, for a caller that wants to keep the ones made before a
    stop.
    """
    if report is None:
        report = []

    def say(text: str = "") -> None:
        out(text)
        report.append(text)

    say("Main processor, Get Version")
    build = None
    for address in MAIN:
        reply, _ = link.request(PC, address, GET_VERSION, window=1.5)
        if reply is None:
            say(f"  {name_of(address)}  no reply")
            continue
        say(f"  {name_of(address)}  {describe(reply.payload)}")
        if address == MAIN[0] and len(reply.payload) > MINOR_OFFSET:
            build = reply.payload[MINOR_OFFSET]
            block = version_block(reply.payload)
            if block:
                say(f"           version block, read as on the Goggles 2: {block}")
    if build is not None:
        say(f"  build field (reply byte {MINOR_OFFSET}): {build}"
            + (f"  = {KNOWN_BUILDS[build]}" if build in KNOWN_BUILDS else "  = not a Goggles 2 build"))
    else:
        say("  build field: not read")

    addresses = list(addresses)
    answers: dict[int, dict[int, bytes]] = {PC: {}, PC0: {}}
    asked = {PC: 0, PC0: 0}

    def summary(complete: bool) -> None:
        """What answered, as far as the sweeps got."""
        if not complete:
            say("")
            say(f"The sweeps were cut short: {asked[PC]} of {len(addresses)} addresses asked"
                f" from 10/1, {asked[PC0]} of {len(addresses)} from 10/0.")
        for sender, label in ((PC, "10/1"), (PC0, "10/0")):
            found = answers[sender]
            say("")
            say(f"Modules that answer Get Version from {label}: {len(found)}"
                + (" (none)" if not found else ""))
            for address in sorted(found):
                say(f"  {name_of(address):5s} {describe(found[address])}")
        only0 = sorted(set(answers[PC0]) - set(answers[PC]))
        only1 = sorted(set(answers[PC]) - set(answers[PC0]))
        say("")
        say("Answering 10/0 only: " + (", ".join(name_of(a) for a in only0) or "none"))
        say("Answering 10/1 only: " + (", ".join(name_of(a) for a in only1) or "none"))
        say(f"Log service {name_of(LOG_SERVICE)}: from 10/1 "
            + ("answers" if LOG_SERVICE in answers[PC] else "no reply") + ", from 10/0 "
            + ("answers" if LOG_SERVICE in answers[PC0] else "no reply"))
        if link.off_sequence:
            say(f"Replies with another sequence number than their request: {link.off_sequence}"
                " (not counted)")

    complete = False
    try:
        for sender, label in ((PC, "10/1"), (PC0, "10/0")):
            for done, address in enumerate(addresses, 1):
                reply, _ = link.request(sender, address, GET_VERSION, window=window)
                asked[sender] = done
                if reply is not None:
                    answers[sender][address] = reply.payload
                if progress and done % 32 == 0:
                    progress(f"sweep from {label}: {done} of {len(addresses)} addresses")
        complete = True
    finally:
        summary(complete)

    say("")
    say(f"Wi-Fi service {name_of(WIRELESS)}: one read of the network name (07/07)")
    reply, _ = link.request(PC, WIRELESS, GET_SSID, window=1.5)
    if reply is None:
        say("  no reply")
    elif not reply.payload or reply.payload[0] != 0:
        status = f"{reply.payload[0]:#04x}" if reply.payload else "empty"
        say(f"  answers with status {status}: the name was not read")
    else:
        length = reply.payload[1] if len(reply.payload) > 1 else 0
        raw = reply.payload[2:2 + length]
        if len(raw) != length:
            say(f"  answers, but the reply is shorter than its length byte says ({len(raw)} of {length})")
        else:
            odd = any(c in raw for c in b"'\r\n")
            say(f"  answers: the name is {length} bytes. It is not printed.")
            say(f"  It contains " + ("a quote or a line break." if odd else "no quote and no line break."))
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="read-only probe of a DJI goggles on USB")
    ap.add_argument("--send", action="store_true", help="transmit (default: print only)")
    ap.add_argument("--yes", action="store_true", help="confirm this talks to the goggles")
    ap.add_argument("--window", type=float, default=0.4,
                    help="seconds to wait for an answer during the sweeps (default 0.4)")
    args = ap.parse_args()

    if not (args.send and args.yes):
        print("dry run. The probe would send, one at a time:")
        print("  2 x Get Version (00/01) to the main processor, from 10/1")
        print("  255 x Get Version (00/01), one to each module address, from 10/1")
        print("  255 x Get Version (00/01), one to each module address, from 10/0")
        print("  1 x a read of the Wi-Fi network name (07/07), from 10/1")
        print("Nothing else: no write, no name change, no file.")
        print(f"With --window {args.window} that takes about "
              f"{int(510 * args.window + 5)} seconds at most.")
        print("add --send --yes to transmit.")
        return 0

    busy = assistant_running()
    if busy:
        print(f"refusing: DJI Assistant is running ({', '.join(busy)}). Close it first.")
        return 2

    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs(os.path.join(HERE, "logs"), exist_ok=True)
    base = os.path.join(HERE, "logs", f"{stamp}-probe")
    report: list[str] = []
    stopped = ""
    transcript = open(base + ".txt", "w", encoding="utf-8", newline="\n")
    transcript.write(f"# probe {stamp}\n")
    link = None
    try:
        link = Link(transcript)
        run(link, report=report, progress=lambda s: print(s, end="\r", flush=True),
            window=args.window)
    except (ProcedureError, transport.TransportError) as exc:
        stopped = f"stopped: {exc}"
        if isinstance(exc, transport.TransportError) and "OUT" in str(exc):
            stopped += ("\n  The goggles did not take a request. Check that they are fully"
                        "\n  started and in their normal state, then run again.")
    except OSError as exc:
        stopped = (f"stopped: {exc}\n  The driver library of DJI Assistant 2 (Consumer Drones Series)"
                   " is missing or cannot be loaded.\n  Is DJI Assistant 2 installed, and is this a"
                   " 64-bit Python?")
    except KeyboardInterrupt:
        stopped = "stopped: interrupted from the keyboard"
    finally:
        if link:
            link.close()
        transcript.close()
    print()
    if stopped:
        print(stopped)
    if any(line.strip() for line in report):      # something was found before the stop, if any
        if stopped:
            report += ["", stopped]
        target = os.path.join(HERE, f"probe-report-{stamp}.txt")
        with open(target, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(f"OpenG2 read-only probe {stamp}\n\n" + "\n".join(report) + "\n")
        print(f"report: {target}")
    print(f"transcript: {base}.txt   (holds every byte, the network name included; keep it)")
    return 4 if stopped else 0


if __name__ == "__main__":
    sys.exit(main())
