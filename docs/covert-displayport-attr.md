# A covert channel in the MSP DisplayPort attribute byte

Betaflight draws its OSD over MSP DisplayPort: it sends `WRITE_STRING` commands
to the DJI air unit, which relays them to the goggles. Each command carries a
one-byte `attr` field. The goggles use two bits of it and discard the rest,
which leaves six bits per string that travel the whole FC → O3 → goggles path
untouched and never show on screen.

## What the goggles do with attr

In `libapp_util.so`, `DisplayPortProcess` (file vaddr `0x113338`) reads the
command at `buf`:

```
buf+0x10  length
buf+0x14  sub-command   (3 = WRITE_STRING)
buf+0x15  row
buf+0x16  column
buf+0x17  attr          <- the byte
buf+0x18  character codes
```

It loads `attr` once — `ldrb w21,[x20,#0x17]` at `0x113998` — and the only use
of the value is `and w9,w21,#0x3` at `0x1139bc`: the font-page bits 0 and 1.
Bits 2..7 are never read again and never branched on; there is no version check
anywhere in the function. Betaflight's own header marks bit 7 as `ATTR_VERSION`
("must be zero"), bit 6 as device-local `BLINK`, and bits 0..1 as the font
page, and it never sets bit 7. So bits 2..7 are free, bit 7 included — the
goggles do not enforce the "must be zero".

## The channel

On the FC, in `writeString`, set bits 2..7 of `attr` and keep the font-page
bits the goggles need:

```
buf[3] = (buf[3] & ATTR_FONT) | (symbol << 2);   // symbol is 0..0x3F
```

The O3 air unit forwards the `attr` byte unchanged — a blink bit (`0x40`) and a
bit-7 symbol both arrived byte-exact at the goggles. Read the symbol back in a
hook on `DisplayPortProcess`, at `buf+0x17`, before the `& 0x3`.

The hook's patch address is `maps_base - 0x7000 + vaddr`, not
`maps_base + vaddr`: the first executable LOAD segment of `libapp_util.so` has
`p_vaddr 0x7000` at file offset 0, so the load bias is `maps_base - 0x7000`.
Patch `maps_base + vaddr` and the detour lands `0x7000` past the function and
never fires. Recompute the bias per library (`llvm-readelf -l`); it is not the
same for `libew_gls.so`.

## Characteristics

Measured with a Betaflight HAKRCF722V2 → DJI O3 Air Unit → Goggles 2, build
10.00.81.84.

- **Width — 6 bits per `WRITE_STRING`** (attr bits 2..7). Bit 6 and bit 7 both
  survive the air unit, so all six are usable. The goggles ignore them whatever
  their value, so the OSD renders normally with the channel running.
- **Rate.** One symbol per `WRITE_STRING`. Betaflight emits them at the OSD
  frame rate (`osd_framerate_hz`, default 12, up to 60). At 12 Hz the measured
  stream was ~346 strings/s (~29 per frame on this OSD) ≈ 2.1 kbit/s raw
  (~260 B/s), and it scales with the frame rate — ~5.2 kbit/s (~650 B/s) at
  30 Hz.
- **Errors: erasure, not corruption.** The MSP frame (FC → O3) carries a CRC
  and the DJI radio link carries its own FEC and CRC, so a damaged frame is
  dropped, never delivered with a flipped bit. A `WRITE_STRING` that arrives has
  an intact `attr`. What the channel loses is whole strings — RF drops, and the
  air unit may not relay a row that did not change. So a framing layer needs a
  sync marker to re-align after a gap and a length or checksum to reject a frame
  that lost a symbol; it does not need bit-error correction.
- **One-way.** FC to goggles only. There is no back channel, so delivery is by
  repetition.

A framing that fits the erasure model: a sync symbol outside the data alphabet,
a length, the data as 4-bit nibbles, and a one-byte checksum; the decoder
re-syncs on the marker and drops any frame whose checksum fails. Sending a fixed
6-byte message in a loop, the goggles-side decoder recovered it 1268 of 1269
times — the one miss a frame that lost a symbol and failed the checksum.

To spend the full six bits of width, pack six payload bits per symbol rather
than one nibble; the width is proven, the nibble framing above just does not use
it.
