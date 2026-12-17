# g2shot — screenshot the DJI Goggles 2 over USB

Grabs the goggles' screen over ADB without UVC. The goggles expose a UVC webcam
gadget (`enable_uvc` → PID `0x0021`), but on stock firmware no producer feeds it
(the UVC work mode is not implemented), so the camera enumerates with no frames.
Instead, g2shot reads the display controller's planes directly via the kernel
debug node `/proc/display/testcmd`:

| plane | content | format |
|------:|---------|--------|
| **7** | full screen: **video + OSD** (writeback) | 32-bit RGB (BGRA) |
| **4** | **video only, no OSD** | NV12, padded line stride **2048** |
| 5 / 6 | OSD / gfx overlay only | 32-bit ARGB |

Read-only and non-disruptive: it only writes a `dumpframe` command to the debug
node and reads the result from `/blackbox` (removed after). No service stop, no
reboot, no writes to protected partitions.

## Native tool (runs on the goggles) — `g2shot.c`

Dumps a plane, converts it on-device and writes a **PNG** to stdout (uses the
device's `libz`). No ffmpeg or host dependencies.

Build with the Android NDK (aarch64):

```sh
aarch64-linux-android28-clang -O2 g2shot.c -lz -o g2shot
adb push g2shot /data/local/tmp/ && adb shell chmod 755 /data/local/tmp/g2shot
```

Use:

```sh
adb exec-out /data/local/tmp/g2shot 7 > full.png      # video + OSD
adb exec-out /data/local/tmp/g2shot 4 > video.png     # video only, no OSD
adb exec-out /data/local/tmp/g2shot 5 > osd.png       # OSD only
# or write to a file on the goggles: g2shot 7 /blackbox/shot.png
```

`g2shot [plane] [outfile|-]` — plane defaults to 7, output defaults to stdout.

## Host wrapper (no on-device binary) — `g2shot.sh`

Does the same orchestration from the host with `adb` + `ffmpeg` (JPEG output):

```sh
./g2shot.sh            # plane 7 (video + OSD)
./g2shot.sh -p 4       # video only, no OSD
./g2shot.sh -p 5 -O    # OSD only, open when done
```

Flags: `-o out.jpg`, `-s SERIAL` (default `$G2_SERIAL`), `-k` keep raw dump,
`-O` open result.

## Notes

- Plane 4 is linear NV12 with a **2048-byte line stride** (1920 visible + 128
  padding), not tiled — read it 2048 wide and crop to 1920.
- Throughput is ADB-bound (~8 fps for a full-frame pull); this is a frame
  grabber, not a real-time stream.
