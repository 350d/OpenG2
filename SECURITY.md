# Safety

Read this before you run anything. OpenG2 runs on hardware its owner owns, for
interoperability and research. The Goggles 2 has no public recovery path, and
with root, DJI's factory tooling is one command away.

## What the tools do to the goggles

| Tool | Sends to the goggles | Needs |
|---|---|---|
| `host/transport.py` | nothing; it only finds and opens the DUML pipe | DJI's driver |
| `host/enable_adb.py` | **writes**: the Wi-Fi network name three times, the third of which restores it, and through it one new file, `/data/enable_uvc` | `--send --yes` |
| `host/probe.py` | **reads only**: the version query, to every module address from `10/1` and from `10/0`, and one read of the Wi-Fi network name | `--send --yes` |
| `host/run_tests.py` | nothing; no test touches USB | |

`enable_adb.py` is the procedure GxVRX publishes for firmware V01.05, nothing
more: it refuses any other firmware, puts the network name back, and reads it
back to check. `probe.py` is for the Goggles Integra and sends no write of any
kind. If its run is cut off, it stops, says so, and keeps what it found.

## Rules

1. **Own goggles only.** Nothing here is for equipment you do not own.
2. **Dry run by default.** `enable_adb.py` and `probe.py` do nothing unless
   given both `--send` and `--yes`. Without them they print what they would
   do.
3. **Stop on surprise.** If the goggles leave USB or change product id, the
   tools stop and say so. `enable_adb.py` also stops if the goggles stop
   answering after they answered. `probe.py` records a silent address as
   `no reply` and goes on.
4. **Everything is logged.** Every byte in both directions goes to `logs/`.

## Before and after the root

- Close DJI Assistant 2 before the tool runs. It holds the interface the tool
  needs.
- The marker file only matters at a boot, so it can be created in stock mode,
  without a reboot. Create it before an update, not after a reboot into
  diagnostic mode.
- **While diagnostic mode is on, the official updater cannot see the goggles.**
  An update needs stock mode.
- Going back to stock is the reverse of the root step: with root ADB, delete
  `/data/enable_uvc` and power-cycle. Do that on purpose, not as part of an
  experiment. From stock V01.14 there is no tested way back to root other than
  the whole procedure again from V01.05.

## What root is, and is not

The shell is uid 0 with every capability, in an SELinux domain that is **not**
unconfined, with SELinux enforcing. Refused even as root: `/proc/modules`,
`/sys/kernel/debug`, other processes' file descriptors and security contexts,
`dmesg`, `/proc/meminfo`, `/proc/uptime`, and some directories.

- The root shell **cannot change the USB configuration** and cannot write the
  USB gadget. Only a boot switches between stock and diagnostic mode, and the
  marker file decides which.
- It can read the raw partitions with `dd`.
- It can set DJI's own properties, and init starts and stops DJI's services on
  those. Be careful with that: the goggles' normal functions depend on them.
- The kernel command line carries the board and production serials and a
  Wi-Fi key. Do not publish it.

## Commands that are never sent

The tools send three DUML commands and no others: a version query (`00/01`),
a read of the Wi-Fi network name (`07/07`) and a write of it (`07/08`). The
version query goes to the main processor in `enable_adb.py` and to every
module address, from both PC addresses, in `probe.py`. The write is used only
inside `enable_adb.py`.

`host/duml/` can send any command. Do not send any other by hand. Named in
DJI's own command table and to stay out of every script:

| Command | Why |
|---|---|
| `00/0b` reboot, `00/45` sleep, `00/47` power | Interrupts or powers off the unit |
| `00/07` enter loader, `00/96` force upgrade, `00/41` update push, `00/08`, `00/09`, `00/0a` | Firmware paths |
| `00/28` delete file, `00/df` log space | Destroys data |
| `00/30` encrypt config, `00/50` set serial | Changes identity or keys |
| `00/70` debug command, `00/f4` start test | Unknown effect |
| `07/0e` | Returns the Wi-Fi password |
| anything named `set`, `switch`, `execute`, `terminate`, `start`, `control`, `delete`, `lock`, `preempt` | Changes state |
| every `0x10` test command | Runs factory test cases |

## What must never be run on the goggles

Root ADB puts DJI's factory tooling one command away. Firmware V01.05 and
V01.14 ship all of this in `/system/bin`. Do not run any of it, and do not
"just try" a flag.

| On the goggles | Why |
|---|---|
| `burn_otp_pigeon_0.sh`, `e3t_rpmb_inject.sh`, `amt_test_cmd efuse` | Write one-time storage. Unrecoverable |
| `test_pigeon_reset.sh`, anything that writes `/sys/class/gpio/gpio0` | Resets the radio chip |
| `unrd` with `-s`, `-d`, `-b` or `-l`; `boot_control` | Rewrite the bootloader's storage and the slot state |
| `dji_upgrade`, `dji_update_engine`, `start_upgrade_test.sh`, `execute_upgrade_test.sh`, `keyrepo_upgrade.sh` | Firmware paths |
| `unrd`, and any message to the security service: "secure debug", activation, `sec_comm` | DJI's authorised debug mode. It is verified against a debug certificate and uses one-time state. A failed attempt may consume it |
| `create_partition.sh`, `clr_factory_dat_zv900.sh`, `clear_log.sh`, `test_emmc.sh`, `mmc_stress_test.sh` | Repartition, factory reset, erase |
| `aging_test.sh`, `amt_data_trans.sh`, and every other `test_*.sh` | Factory test cases; several of them are destructive |
| `kexec` | Replace the running kernel |
| `setenforce`, `mount -o rw`, any write under `/dev/block`, `/sys`, `/proc/sys`, `/system`, `/vendor`, `/cali`, `/factory_data` | Changes the unit's state |
| creating `/data/dji/cfg/clean_log_en`, or `/data/dji/amt/state` containing `aging_test`, `aging_test_local`, `link` or `aging_test_full_cam` | The boot script then runs the factory data clear, or the aging test, at the next start |
| `/dev/mem`, `/dev/fmem` and any other raw memory access | See "Raw memory" |

## Brick vectors

Treat these as unrecoverable:

- Both copies of the boot chain damaged: `normal` and `normal_2`, `scp` and
  `scp_2`, `tos` and `tos_2`, `system` and `system_2`, `vendor` and
  `vendor_2`, and the two bootloader copies on the eMMC's boot partitions.
- The slot state, kept by the bootloader (`unrd`, `boot_control`).
- `/system` written. It is verified at boot with verity in enforcing mode.
- `/vendor/modem_firmware` damaged. The goggles load the radio's firmware from
  here at every boot; without it the radio never starts.
- Any write to one-time storage: eFuse, RPMB (`mmcblk0rpmb`), a chip's OTP.

Nothing in this repository touches any of them. The one deliberate change is
the marker file, and going back to stock is deleting it.

## Raw memory

The root shell can open `/dev/mem` and `/dev/fmem`. Both read physical memory
through the kernel's own map, and an address the kernel has not mapped is a
fatal kernel exception, not an input/output error.

On 2026-12-09 a copy of memory that started at `0x0` and ran past the kernel's
mapped memory panicked the goggles: "Unable to handle kernel paging request",
then "Kernel panic - not syncing: Fatal exception". The firmware's crash path
wrote a minidump and restarted the unit about 40 seconds later, in the same
mode and with root intact. It may not do that every time.

So there are no bulk copies of memory. Nothing in this repository reads
`/dev/mem`. If you go there on your own, the limits are in the first lines of
`/blackbox/system/kmsg.log`, which the root shell can read, and they differ
between firmware versions.

## Logs and backups

`logs/` is excluded from version control. Do not publish it. It holds:

- the Wi-Fi network name, which ends in part of the unit's serial;
- the frames of the root step, with that name in them;
- the frames of the probe, with every reply the goggles gave;
- paths from the goggles.

The probe's report, `host/probe-report-*.txt`, is written to be posted. It
holds no network name, and every long run of letters and digits in a reply is
cut to its ends. Read it once before you post it, all the same.

The kernel log and any copy of a partition carry more: serials, calibration
data, and the unit's device certificate with its private key. Keep such copies
outside every repository, and think before you post an excerpt from one.
