<p align="center">
  <img src="assets/banner.jpg" alt="Open G2 - An Open-Source Framework & Tooling Suite for G2" width="100%">
</p>

# OpenG2

**Root for the DJI Goggles 2 (`ZV900`).**

This repository is here to put a root shell on the Goggles 2 so that more
people can work on the goggles, analog SDR work included.

**Its main job is root.** Analog SDR is in the works and is not part of this
repository yet. What is here is the root procedure, the host code it needs, and
what to know before you use it — plus a [`doom/`](doom/) example of homebrew you
can run once you're in: the original **DOOM** on the goggle panel, with sound,
entirely from userspace. Next to it sits a read-only probe for the Goggles
Integra, which is not rooted yet; see [Integra support](#integra-support).

> Only on goggles you own. The Goggles 2 has no public recovery path, and root
> puts DJI's factory tooling one command away. Read [SECURITY.md](SECURITY.md)
> before you run anything.

## Status

| | |
|---|---|
| Root on firmware V01.05 | **Works.** `host/enable_adb.py`, the procedure [GxVRX](https://github.com/Twotoz/GxVRX) publishes |
| Root on firmware V01.14, the current one | **Works.** Root on V01.05, then DJI's official update with the marker file in place. Done end to end once, on 2026-12-09, on one unit; the V01.05 step itself ran three times |
| Root kept through a firmware update | **Works**, for V01.05 to V01.14. A newer firmware has not been tried |
| Root on the Goggles Integra | **Not yet.** A read-only probe is here and reports from Integra owners are wanted: [Integra support](#integra-support) |
| Analog SDR | **In progress.** Nothing to use yet |
| DOOM on the panel | **Works.** A homebrew example of what root unlocks — GRAPH0 display + audio, ~30fps. See [`doom/`](doom/) |

## Root on firmware V01.14

### What you need

- A Goggles 2 you own, on **firmware V01.05**, booted in stock mode: the PC
  sees `2ca3:0020`, and DJI Assistant 2 sees the goggles.
- If the goggles are on a newer firmware, take them back to V01.05 first.
  That is done in DJI Assistant 2 with its own, built-in downgrade, as for any
  other firmware.
- Windows 10 or 11, with **DJI Assistant 2 (Consumer Drones Series)** installed
  once. Its driver is what the tool talks through. No other driver, no Zadig.
- Python 3.12, the version tested.
- Android platform-tools for the check at the end. They are not bundled.

### Steps

1. Connect the goggles by USB in stock mode and **close DJI Assistant 2**. It
   holds the interface the tool needs.
2. Create the marker file:

   ```sh
   python host/enable_adb.py               # dry run: prints the plan
   python host/enable_adb.py --send --yes
   ```

   The tool reads the firmware build and stops unless it is V01.05. It reads
   the Wi-Fi network name and stops without writing if the name contains a
   quote or a line break. It writes two injected names, then writes the
   original name back and reads it to confirm. The last lines should say
   `network name restored and confirmed`.

   **Do not power the goggles off.** The file only matters at a boot, and it
   is in place now.
3. Start DJI Assistant 2 and run the **firmware update to V01.14**.
4. The goggles restart on their own. **DJI Assistant stays at 85%.** That is
   expected: it waits for an acknowledgement the goggles cannot send once they
   have left stock USB mode. On the goggles the update is complete. On the
   test unit it took about eight minutes.
5. The goggles come back as `2ca3:0021`. Windows binds its camera and ADB
   interfaces to its built-in WinUSB driver by itself; nothing to install.

   ```sh
   adb shell id
   # uid=0(root) ...
   ```

There is no authorisation prompt. With root you can read the raw partitions.
One partition, copied and checked the way the project did it:

```sh
adb shell ls -l /dev/block/by-name                 # find the device of a partition
adb shell sha256sum /dev/block/mmcblk0pN           # the hash on the goggles
adb exec-out "dd if=/dev/block/mmcblk0pN bs=1048576 2>/dev/null" > system.img
sha256sum system.img                               # must be the same value
```

Run those in cmd.exe or from a script: Windows PowerShell 5 re-encodes
redirected output and would corrupt the copy.

### Going back to stock

With root ADB, delete `/data/enable_uvc` and power-cycle:

```sh
adb shell rm /data/enable_uvc
```

The goggles boot as `2ca3:0020` again and DJI Assistant 2 sees them. **From
stock V01.14 there is no tested way back to root** other than the whole
procedure above from V01.05.

### Know this before you start

- It was done on **one unit**. The V01.05 step ran three times, the update
  with the root once.
- At every boot the goggles are a stock `2ca3:0020` device for about five
  seconds before the root takes effect.
- While root is on, the official updater cannot see the goggles. An update
  needs stock mode.
- The root shell is uid 0, but SELinux is enforcing and the shell's domain is
  not unconfined. It **cannot** change the USB mode or reach the USB gadget.
  It can read the raw partitions, and it can start and stop DJI's own services
  through their `dji.*` properties.
- `logcat` and `dmesg` are refused to this shell; `ps -Z` prints no labels;
  the unit has no `awk`.
- The marker cannot be checked without root. "It is there" rests on the tool's
  replies being the same as in the runs that worked.
- This modifies your own hardware. It is not supported by DJI and may affect
  your warranty.

## Integra support

**There is no root for the Goggles Integra yet.** Nothing here changes
anything on an Integra. What is asked of Integra owners is one read-only run.

The Integra connects to a PC the same way the Goggles 2 does (`2ca3:0020`,
the same control pipe), so the way in carries over. The Goggles 2's root step
goes through the goggles' Wi-Fi service, and the Integra is reported to have
no Wi-Fi. Whether that service runs on an Integra anyway decides if the step
can work there, and only a real unit can tell.

### Run the probe

`host/probe.py` asks a Goggles Integra, or a Goggles 2 in stock mode, what it
is and which of its services answer over USB. It sends reads and nothing
else: the version query that DJI Assistant 2 sends when it connects, to the
main processor and then to every module address from each of the two PC
addresses, and one read of the Wi-Fi network name. It writes nothing, changes
nothing, and takes about three and a half minutes.

You need what the root needs: Windows 10 or 11, Python 3.12, and DJI
Assistant 2 (Consumer Drones Series) installed once, because the probe talks
through its driver. **Close DJI Assistant 2 before the run.** The goggles
must be on, in their normal state, and connected with a USB cable that
carries data.

```sh
git clone https://github.com/unRealityWorks/OpenG2.git     # or: Code, then Download ZIP
cd OpenG2
python host/probe.py                  # dry run: prints the plan
python host/probe.py --send --yes
```

Two things are written into `host/`:

- `probe-report-<date>.txt`, the report. **This is the file to send.** It
  holds the firmware and which addresses answered, with long digit runs cut.
  No network name, no serial.
- `logs/`, every byte sent and received, the network name included. Keep it,
  and do not post it.

### Which firmware

Run the probe on whatever the Integra has now: that changes nothing, and it
already tells us whether the Wi-Fi service is there. **The report that
counts most is from an early firmware.** On the Goggles 2 the root step works
on its early firmware V01.05 only; what blocks it on the later ones is not
known. The Integra's firmware is numbered the same way, but the Integra
started later than the Goggles 2, so which of its versions matches V01.05
cannot be said yet. If you are willing to change the firmware on your own
goggles, take them to the **oldest version DJI Assistant 2 offers** and run
the probe there. That downgrade is DJI Assistant 2's own, built-in one, as
for any other firmware. Give the version with the report either way; the
form asks for it.

### Send the result

Either way helps, and both are public, so every owner can see which firmware
versions have been looked at:

- **Open an issue**: [new report, pre-filled](https://github.com/unRealityWorks/OpenG2/issues/new?title=Integra%20probe%20report&body=%2A%2AModel%3A%2A%2A%20Goggles%20Integra%0A%2A%2AFirmware%20version%2A%2A%20%28Settings%2C%20About%29%3A%0A%0A%2A%2AReport%2A%2A%20%28the%20whole%20of%20%60host%2Fprobe-report-%3Cdate%3E.txt%60%29%3A%0A%0A%60%60%60%0A%28paste%20it%20here%29%0A%60%60%60%0A%0A%2A%2AAnything%20unusual%20during%20the%20run%3A%2A%2A%0A%0ADo%20not%20attach%20the%20%60logs%2F%60%20folder.%20It%20holds%20every%20byte%20the%20goggles%20answered%2C%20the%20network%20name%20included.%0A).
  Paste the report in.
- **Or open a pull request** that adds the report under `integra-reports/`.
  The note in that folder says how to name it.

A Goggles 2 in stock mode can be probed the same way. Those reports are
welcome as the reference.

### What a report tells

- **The Wi-Fi service answers** (listed as `27/0`). The Goggles 2's step has
  something to attach to on the Integra, and the next step is worked out
  with that owner. Nothing in this repository does that step on an Integra
  yet.
- **Nothing answers at `27/0`.** The step has nothing to attach to. The
  services that answer only the second PC address (`10/0`) are then the
  places to look next.

## How it works

On firmware V01.05, the Wi-Fi service (`/system/bin/dji_network`) passes the
network name it is given into a shell command without escaping it:

```
wpa_cli -i wlan0 set_network 0 ssid '"<name>"'
```

A name made of a quote, a line break, a command and another line break runs
that command. The tool uses this once, to create `/data/enable_uvc`, and puts
the network name back. That is the procedure GxVRX publishes; `enable_adb.py`
performs the same three name writes, in the same order with the same pauses.

**The file is the root.** The last thing the boot script
`/system/bin/start_dji_system.sh` does is look for it:

```
if [ -f /data/enable_uvc ]; then test_usb_property.sh 1 & fi
```

That script sets the USB configuration to `uvc,bulk,adb`. The USB
configuration file, `init.e3t.usb.rc`, binds it to product id `0x0021` and
starts `adbd` with a root label. The marker only matters at boot, which is why
it can be created in stock mode, without a reboot.

V01.14 was read from its partition image: the same check in the boot script,
the same USB configuration, and a byte-identical Wi-Fi service. What has not
been tried is the Wi-Fi name step on V01.14 itself, so `enable_adb.py` refuses
that firmware, and the route to root on V01.14 is: root on V01.05, leave the
file in place, update. The update does not wipe `/data`, and the new firmware
honours the file at its first boot.

## Layout

```
host/
  enable_adb.py   the V01.05 root step; dry run by default
  probe.py        read-only questions for a Goggles Integra, or a Goggles 2 in stock mode; dry run by default
  transport.py    opens the DUML pipe (USB interface 4 of 2ca3:0020); sends nothing
  run_tests.py    the test suite; nothing in it touches USB
  duml/           DUML v1 codec and client, from OpenDJI (MIT)
  tests/          the tests of this project
integra-reports/
  probe reports sent by pull request
```

## Requirements

- Windows 10 or 11 with DJI Assistant 2 (Consumer Drones Series) installed
  once. `transport.py` calls the driver library that installation puts in
  `System32`; nothing of it is redistributed here.
- Python 3.12. The DUML codec uses only the standard library.
- Android platform-tools, found through `PATH`. They are not bundled.

## Tests

```sh
python host/run_tests.py
```

Nothing in the tests touches USB. They pin the codec to frames captured from
a Goggles 2 and run `enable_adb.py` and `probe.py` against a stand-in for the
goggles.

## Safety

Read [SECURITY.md](SECURITY.md). In short:

- Your own goggles only.
- `enable_adb.py` is the only tool here that writes: the Wi-Fi name three
  times, the third of which restores it, and one new file in `/data`. Without
  `--send --yes` it only prints what it would do.
- `probe.py` sends reads only, and it too needs `--send --yes` for that.
  Without them it only prints what it would do.
- While diagnostic mode is on, the official updater cannot see the goggles.
- The unit ships with DJI's factory scripts. Several of them write one-time
  storage or erase the unit. Do not run any of them. `SECURITY.md` lists them.
- Do not copy the goggles' memory in bulk. Past the kernel's mapped memory it
  panics the unit.
- The tools' transcripts hold the unit's Wi-Fi network name. Keep `logs/` out
  of anything you publish.

## What this repository does not contain

No DJI software, firmware or keys. No logs, transcripts or backups. No unit
identifiers: the goggles this was done on are not distinguishable from any
other. No binaries: nothing here has to be built.

## License and credits

MIT, see [LICENSE](LICENSE). The DUML codec and client come from OpenDJI
(MIT); their licence text is in [LICENSE-OpenDJI.txt](LICENSE-OpenDJI.txt).
The V01.05 root procedure is the one GxVRX publishes; `enable_adb.py` follows
its steps and shares no code with it. [NOTICE](NOTICE) lists every source.
