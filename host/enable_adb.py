#!/usr/bin/env python3
"""enable_adb.py: the published root-ADB procedure for DJI Goggles 2 firmware V01.05.

This is the method published by Twotoz in GxVRX
(https://github.com/Twotoz/GxVRX, app/device/goggles.js), reimplemented here
so it runs over the driver DJI Assistant already installed, without Zadig.

On firmware V01.05 the wireless module (27/0) passes the Wi-Fi network name
it is given (07/08) into a shell command without escaping. A name made of a
quote, a line break, a command and another line break therefore runs that
command. The published procedure uses this once, to create the marker file
/data/enable_uvc, then puts the network name back. At the next boot the
marker makes the goggles start in diagnostic mode: USB id 2ca3:0021 with a
root ADB shell.

V01.06 and later are not affected; the tool refuses them.

This writes to the goggles: the network name three times (the third restores it)
and, through the unescaped shell command, one new file in /data. GxVRX's
"Return to stock mode" (delete the file over ADB, reboot) undoes it.

Dry run by default. --send --yes transmits. Every byte is logged under logs/.

    python host/enable_adb.py
    python host/enable_adb.py --send --yes
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import transport  # noqa: E402
from duml.frame import CMD_TYPE_ACK, Frame, decode_stream, encode  # noqa: E402

PC = 0x2A                 # PC address 10/1
E3T = ((5 & 7) << 5) | 28  # module 28/5, answers the version query
WIRELESS = 0x1B           # module 27/0, the Wi-Fi module

GET_VERSION = (0x00, 0x01)
GET_SSID = (0x07, 0x07)
SET_SSID = (0x07, 0x08)

AFFECTED_BUILD = 70        # V01.05; V01.14 answers 81
BUILD_NAMES = {70: "V01.05", 81: "V01.14"}
MINOR_OFFSET = 19          # byte of the version reply that carries the build
MAX_NAME = 32

MARKER = "/data/enable_uvc"
# Exactly the three names GxVRX writes, in its order, with its pauses.
STEPS = (
    ("inject", f"'\ntouch {MARKER}\n'".encode(), 0.5),
    ("flush", b"'\nsync\n'", 0.4),
)

# Periodic traffic from the goggles that is never a reply: 00/81 and 09/43.
IGNORE = {(0x00, 0x81), (0x09, 0x43)}


class ProcedureError(RuntimeError):
    pass


def assistant_running() -> list[str]:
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


def safe_name(name: bytes) -> bool:
    """A name the procedure can read back and restore: no quote, no line break."""
    return 0 < len(name) <= MAX_NAME and not any(c in name for c in b"'\r\n")


class Link:
    """Request/reply on the DUML pipe, with a byte transcript."""

    def __init__(self, transcript, t: transport.Transport | None = None) -> None:
        self.t = t or transport.find()
        self.buf = bytearray()
        self.seq = 0x6100
        self.log = transcript
        self.log.write(f"# {self.t.label}\n")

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

    def request(self, command: tuple[int, int], payload: bytes = b"", window: float = 2.0):
        """Send one request and return (reply payload or None, other frames seen)."""
        self.seq = (self.seq + 1) & 0xFFFF
        req = Frame(PC, WIRELESS if command[0] == 0x07 else E3T, self.seq, CMD_TYPE_ACK,
                    command[0], command[1], payload)
        wire = encode(req)
        self.t.write(wire)
        self.log.write(f"TX {wire.hex()}\n")
        self.log.flush()
        others = 0
        for frame in self.frames(window):
            if (frame.cmd_set, frame.cmd_id) in IGNORE:
                continue
            if (frame.cmd_set, frame.cmd_id) == command and frame.sender == req.receiver:
                return frame.payload, others
            others += 1
        return None, others

    def close(self) -> None:
        self.t.close()


def read_build(link: Link) -> tuple[int, bytes]:
    payload, _ = link.request(GET_VERSION)
    if payload is None or len(payload) <= MINOR_OFFSET:
        raise ProcedureError("no version reply from module 28/5")
    return payload[MINOR_OFFSET], payload


def read_name(link: Link) -> bytes:
    payload, _ = link.request(GET_SSID)
    if payload is None or len(payload) <= 2:
        raise ProcedureError("the network name could not be read (no reply)")
    if payload[0] != 0:
        raise ProcedureError(f"the network name could not be read (status {payload[0]:#04x})")
    length = payload[1]
    name = payload[2:2 + length]
    if len(name) != length:
        raise ProcedureError("the network name reply is shorter than its length byte says")
    return name


def write_name(link: Link, name: bytes) -> bytes | None:
    if not 0 < len(name) <= MAX_NAME:
        raise ProcedureError("network name must be 1 to 32 bytes")
    payload, _ = link.request(SET_SSID, bytes([len(name)]) + name)
    return payload


def main() -> int:
    ap = argparse.ArgumentParser(description="published V01.05 root-ADB procedure")
    ap.add_argument("--send", action="store_true", help="transmit (default: print only)")
    ap.add_argument("--yes", action="store_true", help="confirm this writes to the goggles")
    args = ap.parse_args()

    if not (args.send and args.yes):
        print("dry run. The procedure would:")
        print(f"  1. read the firmware build from 28/5 and stop unless it is V01.05")
        print(f"  2. read the Wi-Fi network name from 27/0 and stop unless it can be restored")
        for step, name, pause in STEPS:
            shown = name.decode().replace("\n", "\\n")
            print(f"  3. write the network name {shown!r}   [{step}], wait {pause:.1f} s")
        print(f"  4. write the original network name back and read it to confirm")
        print(f"\nThe result is the marker file {MARKER}; the goggles switch to root ADB at the next boot.")
        print("add --send --yes to transmit.")
        return 0

    busy = assistant_running()
    if busy:
        print(f"refusing: DJI Assistant is running ({', '.join(busy)}). Close it first.")
        return 2

    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs(os.path.join(HERE, "..", "logs"), exist_ok=True)
    base = os.path.normpath(os.path.join(HERE, "..", "logs", f"{stamp}-enable-adb"))
    transcript = open(base + ".txt", "w", encoding="utf-8", newline="\n")
    transcript.write(f"# enable_adb {stamp}\n")

    link = None
    try:
        link = Link(transcript)
        return run(link)
    except (ProcedureError, transport.TransportError) as exc:
        print(f"stopped: {exc}")
        return 4
    finally:
        if link:
            link.close()
        transcript.close()
        print(f"transcript: {base}.txt")


def run(link: Link, out=print, pause=time.sleep) -> int:
    """The procedure on an open link. Returns the program's exit code."""
    build, _ = read_build(link)
    if build != AFFECTED_BUILD:
        out(f"firmware build field {build} ({BUILD_NAMES.get(build, 'unknown')}) is not "
            f"V01.05. The published procedure applies to V01.05 only; nothing was written.")
        return 3
    out(f"firmware: V01.05 (build field {build})")

    original = read_name(link)
    if not safe_name(original):
        out("the current network name contains a quote or a line break, so it cannot be "
            "restored safely. Nothing was written.")
        return 3
    out(f"current network name: {len(original)} bytes, read back fine")

    for step, name, wait in STEPS:
        reply = write_name(link, name)
        status = "no reply" if reply is None else f"reply {reply.hex()}"
        out(f"  {step:7s} name written ({status}), waiting {wait:.1f} s")
        link.log.write(f"# step {step}: reply {status}\n")
        link.log.flush()
        pause(wait)

    reply = write_name(link, original)
    out("  restore original network name written "
        f"({'no reply' if reply is None else f'reply {reply.hex()}'})")
    pause(0.3)
    try:
        now = read_name(link)
    except ProcedureError:
        now = b""
    if now != original:
        out(f"WARNING: the network name could not be confirmed. Set it back on the goggles: "
            f"it was {original.decode('ascii', 'replace')!r}.")
    else:
        out("  network name restored and confirmed")
    out("\nDone. Power the goggles off and on. They should come back as 2ca3:0021 with a "
        "root ADB interface.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
