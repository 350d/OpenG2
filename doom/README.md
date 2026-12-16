# DOOM on the DJI Goggles 2  🎮

Hardware-confirmed: the original id Software **shareware DOOM** running on the real
Goggles 2 panel at **~30 fps with sound**, entirely homebrew — our own GRAPH0 display
path, native engine + input, no DJI app, no radio, no CEVA.

Static AArch64 **doomgeneric** with a G2 (Eagle) backend renders to the **GRAPH0**
display plane (plane 5, 1920×1080 RGBA8888) and mixes SFX to PCM. Input: goggle
touchpad/buttons **plus any USB/Bluetooth keyboard, mouse, or gamepad** — with
**mouse-look** and optional **headtracker aiming**.

## ⚠️ Running alongside other mods — clean up before analog ⚠️
Run Doom and the analog/HaloOS mods in **separate sessions**, and clear Doom
off the device before you (re)install or use analog. Two reasons:

- **One mod at a time.** Doom stops the DJI compositor while it runs. A
  hard-killed session (or the wear sensor blacking the panel) can leave
  `dji_media_server` / `dji_glasses` / `dji_arhome` stopped, so the normal UI
  and analog won't come up until you reboot.
- **Remove Doom before (re)installing HaloOS.** The HaloOS web installer treats
  a rooted / already-populated device as "already installed" and skips laying a
  clean base — so leftover homebrew files can turn a reinstall into a conflicted
  one (a known cause of analog acting up). Clearing Doom first keeps that install
  clean.

Good news: Doom is **fully confined to `/data/local/tmp` + a few `/data` FIFOs**.
It installs **no boot hooks and nothing in `/blackbox`**, so a reboot clears any
runtime state and removing its files removes every trace — the full footprint is
under **[Remove it](#remove-it)** below. (A one-command clean-up script is in
on-device testing and will be added there once verified.)

## How it works (the display + audio trick)
`doomg2` is glibc-static and can't link the device's bionic HAL libs, so two tiny
**bionic helpers** bridge to the hardware (both built with the Android NDK), and the
game talks to them over plain pipes:

- **Display:** stock `/system/bin/test_disp` runs a proven auto-test config
  (`rung_doom.json`) that does all the hard GRAPH0 setup (acquire plane 5, blending
  α=255, port 7). `g2feed.so` is `LD_PRELOAD`ed into it: it captures the display
  buffer on the first push and then feeds Doom's frames (from `/data/doom.pipe`)
  straight into that buffer at full rate. doomg2 is unchanged.
- **Audio:** `g2play` reads Doom's PCM (`/data/doom.audio`) and writes it to the
  codec via libtinyalsa (card 0, device 0, S16 stereo 11025 Hz) with underrun
  recovery. (Stock `tinyplay` can't stream a pipe — it needs a seekable file.)

## Files
- `doomg2` — the game (static aarch64, ~1.2 MB).
- `doom1.wad` — **original shareware DOOM** data (Episode 1, ~4 MB). Default WAD. `freedoom1.wad` (free/BSD) also included; swap via `DOOM_WAD=`.
- `g2feed.so` — bionic LD_PRELOAD display feeder (pipe → GRAPH0).
- `g2play` — bionic audio player (pipe → PCM device, low latency).
- `rung_doom.json` + `hello_1920x1080_argb.bin` — test_disp config + seed frame.
- `g2_doom_feed.sh` — the runner (ties it all together).
- `g2_doom_headtrack.sh` — optional headtracker→turn feed.

libtinyalsa.so / libduml_hal.so are **not** shipped here — they already live on the
device at `/system/lib64` (the helpers load them via `LD_LIBRARY_PATH=/system/lib64`).

## ⚠️ Wear sensor (do this first)
The goggles power the panels off when the **wear/proximity sensor** (on the cyttsp5
controller) reads "not worn." Either **wear the goggles** or **cover that sensor with
OPAQUE tape** before and for the whole session — a translucent cover can flicker it to
"not worn" and black the screen mid-run. If the panel is black with everything else
looking fine, this is almost always why. The full DJI stack must have booted at least
once this power cycle (it powers the LCD); if `start_dji_system` was stopped, run
`adb shell start start_dji_system` first (the UI returns) before launching Doom.

## Deploy + run (from your PC)
```powershell
adb push doomg2 doom1.wad g2feed.so g2play g2_doom_feed.sh g2_doom_headtrack.sh /data/local/tmp/
```
```powershell
adb shell "mkdir -p /data/local/tmp/og2/input; cp /data/local/tmp/hello_1920x1080_argb.bin /data/local/tmp/og2/input/ 2>/dev/null"
```
(Push `rung_doom.json` to `/data/local/tmp/og2/` and `hello_1920x1080_argb.bin` to `/data/local/tmp/og2/input/`.)
```powershell
adb shell sh /data/local/tmp/g2_doom_feed.sh
```
The runner stops only the compositor (panel stays lit), launches test_disp+g2feed,
g2play, then Doom. Quit = kill the adb shell (or it ends with the script). It then
restarts the compositor to restore the normal UI. Display-only: prefix `G2_NOAUDIO=1`.

## Controls
- **USB / Bluetooth keyboard** — full map (arrows, Ctrl=fire, Space=use, Shift=run, Alt=strafe, 1-7 weapons, Esc/Enter, y/n). Hot-detected on plug/pair.
- **USB / Bluetooth mouse** — **smooth mouse-look** (turn), left-click = fire, right = use.
- **USB / Bluetooth gamepad** — left stick turn/move, A=fire B=use X=run, Start/Select = enter/esc.
- **Goggle touchpad** — analog stick: swipe = turn/move, **tap = fire**.
- **Goggle buttons** — pair = use; edge keys HOME=fire MENU=enter BACK=esc SEARCH=run.
- **Headtracker** — turn your head to turn (smooth, fed as mouse-turn); see below.

Connection note: USB-C is busy with adb; a USB HID needs the port in host mode
(hot-plug after launch — the input layer re-scans every ~1 s), or use **Bluetooth**.
Tunables: `DOOM_MOUSE_SCALE`, `DOOM_TOUCH_THRESH`.

## Sound notes
SFX only (no music), ~130 ms latency. `g2play` uses a 128×3-frame PCM buffer + a 4 KB
pipe for low latency; if audio is ever choppy on a busier build, raise the period in
`g2play.c` (`cfg[2]`/`cfg[3]`, e.g. 256×2) and rebuild. doomg2 ignores SIGPIPE and
retries the audio-pipe open, so a missing/late player just means silence, never a crash.

## Headtracker aiming (bonus)
```powershell
adb shell sh /data/local/tmp/g2_doom_headtrack.sh
adb shell "DOOM_HEADTRACK_PIPE=/data/doom.ht sh /data/local/tmp/g2_doom_feed.sh"
```
Needs head-tracking active + the `glass imu` log readable. Tune `DOOM_HEADTRACK_SCALE`.

## Rebuild
- Game: `../build_g2.sh` (static aarch64; output `doomgeneric/doomgeneric/doomg2`, then strip).
- Helpers (NDK r27c): `cd ../g2disp && aarch64-linux-android24-clang ... g2feed.c -o g2feed.so -ldl`
  and `... g2play.c -o g2play -ltinyalsa -Wl,--allow-shlib-undefined` (link against the
  local copies of `libduml_hal.so` / `libtinyalsa.so`, kept out of the repo).
- Backend sources: `doomgeneric/doomgeneric/doomgeneric_g2.c`, `g2_sound_pcm.c`,
  `g2_sound_stub.c` (+ one-line `i_sound.c` SDL-include patch); helpers in `g2disp/`.

## Gotchas (learned the hard way)
- **Writable CWD:** doomg2 writes `.default.cfg`/`.savegame` in its working dir; the
  runner `cd`s to `/data/local/tmp`. A read-only CWD makes it exit right after input init.
- **Kill stale `test_disp`** between runs (`pkill -9 test_disp`) or a zombie holds the
  plane → `aquire plane -1 fail`.
- Restarting `start_dji_system` re-enumerates USB, so adb briefly drops/reconnects.

## Remove it
Doom's **entire footprint** — clear this before you (re)install or use analog.
Nothing outside this list is touched:
- `/data/local/tmp/doomg2`, `doom1.wad`, `freedoom1.wad`
- `/data/local/tmp/g2feed.so`, `g2play`
- `/data/local/tmp/g2_doom_feed.sh`, `g2_doom_headtrack.sh`
- `/data/local/tmp/.default.cfg`, `doomsav*.dsg` (config + savegames)
- `/data/local/tmp/og2/` (test_disp config, seed frame, logs)
- `/data/doom.pipe`, `/data/doom.audio`, `/data/doom.ht` (runtime FIFOs)

To remove it now: delete those paths (e.g. `adb shell rm -rf /data/local/tmp/og2`
and the files above), then reboot to restore the DJI UI. Doom writes nothing to
`/blackbox` and installs no boot hooks, so that is a **complete uninstall**.

A one-command clean-up script (`g2_doom_clean.sh`) that does all of this and
restarts the DJI UI for you is **in on-device testing and will be added here once
verified.** Note: it clears only Doom's own files — it is *not* a general leftover
scrubber for a device that other mods or roots have touched.

## Licensing
- `src/doomgeneric_g2.c`, `src/g2_sound_pcm.c`, `src/g2_sound_stub.c` and the
  `src/i_sound.c.patch` are backends for **doomgeneric** and are **GPLv2** (they
  derive from Doom). doomgeneric itself (GPLv2, © id Software / contributors) is
  **not** vendored here — clone it from https://github.com/ozkl/doomgeneric and
  drop these files into `doomgeneric/doomgeneric/`, apply the patch, then build.
- `g2disp/g2feed.c` and `g2disp/g2play.c` are original glue and are offered under
  this repository's MIT license. They link the device's own `libduml_hal.so` /
  `libtinyalsa.so` at build time; those DJI libraries are **not** included — pull
  them from your unit's `/system/lib64`.
- No DJI firmware, keys, or binaries are included in this tree.
