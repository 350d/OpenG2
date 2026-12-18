# Autostart and custom code execution on DJI Goggles 2 (V01.14)

Notes from the V01.14 (`10.00.81.84`, build 2025-02-26) filesystem dump and
kernel ELF (`kern.elf`), combined with the post-root work in this fork.

Only on goggles you own. Read [SECURITY.md](../SECURITY.md) first.

## 1. Why the kernel patch cannot be persisted on flash

The boot chain is cryptographically verified before Linux starts:

| Layer | Mechanism | Result of modification |
|---|---|---|
| Little Kernel (LK) | Hardware root of trust in SoC eFuses; LK verifies RSA/ECC signatures over `normal`, `normal_2`, `scp`, `tos` | Boot failure, slot fallback, or unrecoverable hard brick |
| Android dm-verity | Early boot uses `androidboot.veritymode=enforcing`, `androidboot.verity=1`, `restart_on_corruption`; verifies hash trees of `/system` and `/vendor` | Immediate kernel panic |
| Redundant slots | `_2` copies of the boot chain and two bootloader copies on eMMC boot partitions | Damage to both copies is unrecoverable |

Without DJI's private signing keys, a flash-level kernel or system patch is
cryptographically impossible.

### Volatile alternative: SELinux permissive via `devmem`

KASLR is off (`kmemleak=off` in the kernel cmdline), so the physical address of
`selinux_enforcing` is fixed across reboots:

- `kern.elf` virtual address: `0xffffff80092c85b4`
- Physical address: `0x12c85b4`

```sh
/sbin/busybox devmem 0x12c85b4 32      # read: 1 = enforcing, 0 = permissive
/sbin/busybox devmem 0x12c85b4 32 0    # switch to permissive system-wide
```

This writes one aligned 32-bit word inside already-mapped kernel data. Never
scan or bulk-copy `/dev/mem`; an unmapped address is a fatal kernel exception.
The flag reverts to enforcing on reboot.

### SELinux execution context

- `start_dji_system`, `dji_upgrade`, and `su_28_0` have no `execute` /
  `execute_no_trans` rules on `system_data_file`, `cache_file`, or
  `bluetooth_data_file` in enforcing mode.
- `shell_28_0` has `execute` and `execute_no_trans` on `system_data_file` and
  `unlabeled_28_0`.
- `start_dji_system` has access to `kmem_device_28_0` (`chr_file ioctl read
  write`), so `devmem` is reachable from boot scripts even without an ADB shell.

Consequence: any custom code run from `/data` or `/cache` must first clear
enforcing:

```sh
/sbin/busybox devmem 0x12c85b4 32 0
```

## 2. Boot chain and existing autostart triggers

`init.e3t.rc`:

```rc
service start_dji_system /system/bin/start_dji_system.sh
    class main
    oneshot

service adbd /system/bin/adbd --root_seclabel=u:r:su:s0
    class core
    disabled
    seclabel u:r:adbd:s0
```

`system/bin/start_dji_system.sh` runs on every boot (extracts the relevant
parts):

```sh
start_upgrade_test.sh -s -r &      # line 194: reload saved upgrade_test command

if [ -f /data/enable_uvc ]; then   # line 279: OpenG2 root-ADB marker
    test_usb_property.sh 1 &
fi

sleep 5
if [ -f /data/dji/amt/state ]; then
    amt_state=`cat /data/dji/amt/state`
    if [ "$amt_state"x == "aging_test"x -o ... ]; then
        nice -n 10 /system/bin/aging_test.sh
    fi
fi
```

Also in the same script: `clear_log.sh` is called on every boot, and
`/data/dji/cfg/clean_log_en` triggers `clr_factory_dat_zv900.sh` (factory
cleanup, including `rm -rf /cache/*`). Never create that marker.

Persistent writable partitions (from `fstab.e3t`, ext4 `rw`):

| Partition | Mount | Notes |
|---|---|---|
| `userdata` | `/data` | Survives reboots and official updates up to V01.14 |
| `cache` | `/cache` | `formattable`; writable and preserved on normal boots |
| `blackbox` | `/blackbox` | Logs and upgrade data |
| `factory` | `/factory_data` | Factory data; do not modify |
| `cali` | `/cali` | Calibration; do not modify |

`/system` and `/vendor` are verity-protected and must not be written.

## 3. Option A — external USB companion over root ADB (recommended)

The safest and cleanest method. No flash writes, fully reversible.

1. The marker `/data/enable_uvc` already makes the goggles boot into root ADB:
   `test_usb_property.sh 1` sets `sys.usb.config none` and then
   `sys.usb.config uvc,bulk,adb`. `init.e3t.usb.rc` starts `adbd` with
   `--root_seclabel=u:r:su:s0`, sets USB product ID `0x0021`, and binds the
   gadget.
2. An external host (Raspberry Pi Zero, ESP32-S3 USB Host, PC) waits for the ADB
   device (`2ca3:0021`) and runs:

```sh
adb shell /sbin/busybox devmem 0x12c85b4 32 0
adb push payload.so /data/local/tmp/
adb shell /data/local/tmp/inject "$(pidof dji_glasses)" /data/local/tmp/payload.so
```

3. Nothing is written to the boot chain, `/system`, or `/cache`. To return to
   stock, remove `/data/enable_uvc` and power-cycle.

### Creating `/data/enable_uvc` on V01.05

`host/enable_adb.py` exploits the unescaped Wi-Fi SSID in DUML `07/08` (module
`27/0`): it writes the name three times — first the injection
`'\ntouch /data/enable_uvc\n'`, then `'\nsync\n'`, then restores the original
SSID. V01.06 and later are not affected; the tool refuses them.

## 4. Option B — `upgrade_test load_cmd` via `/cache/upgrade_test/`

A built-in mechanism that executes an arbitrary shell command as root on every
boot. One-shot: the command is deleted after it is read.

### Call chain

1. `start_dji_system.sh`: `start_upgrade_test.sh -s -r &`
2. `start_upgrade_test.sh` (`-r`): `upgrade_test load_cmd &`
3. `upgrade_test` (`system/bin/upgrade_test`), `load_saved_cmd` at
   `0x4adc`–`0x4c94`:
   - reads int tag `client_saved_cmd_size`;
   - `calloc(size + 2, 1)`;
   - reads block `UP_TEST_SAVED_CMD` via `upgrade_info_read_block(...)`;
   - deletes the tag and block (`upgrade_info_del_tag`, `upgrade_info_del_block`);
   - null-terminates and calls `system(cmd)`.

### NVM storage format

Configured in `system/etc/dji.json`:

```json
"upgrade_info_path": "/cache/upgrade_test/"
```

Implemented in `system/lib64/libupgrade_common.so`:

- Tags: `/cache/upgrade_test/upgrade_info`, text lines `<tag>:<value>\n`.
- Blocks: `/cache/upgrade_test/UP_INFO_BLK_UP_TEST_SAVED_CMD`, raw bytes of
  length `size`.

Example content:

- `/cache/upgrade_test/upgrade_info`:
  ```
  client_saved_cmd_size:64
  ```
- `/cache/upgrade_test/UP_INFO_BLK_UP_TEST_SAVED_CMD`: the command bytes.

The command must first clear enforcing, for example:

```sh
/sbin/busybox devmem 0x12c85b4 32 0; /data/local/tmp/run.sh
```

### Caveats

- One-shot: `load_saved_cmd` removes the tag and block before executing.
- `/cache` is `formattable` and is wiped by factory reset,
  `clr_factory_dat_zv900.sh` (`cd /cache && rm -rf /cache/*`) and
  `test_mp_stage.sh erase`.
- In enforcing mode the `start_dji_system` domain lacks execute permission on
  `/data`/`/cache`, so the `devmem` step must come first.

## 5. Option C — hijack `/data/misc/bluetooth/simple_app`

- `wifi_bt_bss_mgmt.sh` copies `/system/bin/simple_app` to
  `/data/misc/bluetooth/simple_app` only if it does not exist, then
  `bt_bsa_app` runs `cd /data/misc/bluetooth/ && ./simple_app --hci 030C00`.
- The file lives on `/data`, so it survives reboots.
- SELinux context is `bluetooth_data_file`; execution from this context is
  restricted in enforcing mode. The file is restored from `/system/bin` if
  deleted.
- Less reliable than Options A and B.

## 6. Option D — `dji_agent` DUML upgrade path

`dji_agent` processes DUML commands `0x7`–`0xa` and unpacks/executes
`/data/upgrade/temp.zip`:

```c
popen("busybox tar -xvf /data/upgrade/temp.zip -C /data/upgrade", "r");
popen("cd /data/upgrade; chmod 777 upgrade.sh; ./upgrade.sh", "r");
```

Requires an external DUML trigger and package verification, so it is not a
boot-time autostart. Do not use factory upgrade paths
(`dji_upgrade`, `dji_update_engine`, `start_upgrade_test.sh`,
`execute_upgrade_test.sh`).

## 7. Summary

| Option | Persistence | Needs host at boot | SELinux risk | Safety |
|---|---|---|---|---|
| A. USB companion via `/data/enable_uvc` root ADB | Marker on `/data` | Yes (external host) | Lowest — permissive applied over ADB | Reversible |
| B. `upgrade_test load_cmd` (`/cache/upgrade_test/`) | One-shot file pair on `/cache` | No | Medium — needs `devmem` first | Reversible; `/cache` can be wiped |
| C. Replace `/data/misc/bluetooth/simple_app` | File on `/data` | No | High — `bluetooth_data_file` execution | Restored if deleted |
| D. `dji_agent` `upgrade.sh` | File on `/data` | External DUML trigger | High | Not an autostart |

### Recommended method

Two picks, by constraint:

- **Safest, if a host is already attached at boot — Option A.** Permissive is applied live over ADB, nothing on the goggles ever runs with a stale enforcing bypass, and returning to stock is just `rm /data/enable_uvc`. Needs an external companion (Pi Zero / ESP32-S3 / PC) present every boot, so it is not standalone.
- **Most elegant standalone autostart — Option B.** It rides DJI's own `start_dji_system.sh -> start_upgrade_test.sh -r -> upgrade_test load_cmd` path, so no external hardware, no new service, and no touch of the verity-protected `/system`/`/vendor` or the boot chain — only two plain files on the formattable `cache` partition. The whole command runs inline in the `start_dji_system` domain, which already holds `kmem_device` access, so the `devmem` permissive flip works with no helper.

  Option B's one caveat is that `load_saved_cmd` deletes the tag and block before `system(cmd)`, so it fires once. Make it re-arm itself: the payload rewrites the pair on each boot.

  ```sh
  # /cache/upgrade_test/UP_INFO_BLK_UP_TEST_SAVED_CMD content (the boot command):
  /sbin/busybox devmem 0x12c85b4 32 0; /data/local/tmp/boot.sh; \
  /data/local/tmp/rearm.sh      # rewrites upgrade_info + the block for next boot
  ```

  Keep the actual payload (`boot.sh`) and the re-arm helper on `/data` so a `/cache` wipe only disarms autostart (fail-safe) rather than losing the payload; a single re-run of the one-time setup re-arms it. This is the cleanest fully-on-device trigger that still obeys every SECURITY.md rule.

## 8. Safety reminders

- Never run: `burn_otp_pigeon_0.sh`, `e3t_rpmb_inject.sh`, `amt_test_cmd efuse`,
  `test_pigeon_reset.sh`, `unrd`, `boot_control`, `kexec`, `dji_upgrade`,
  `dji_update_engine`, `start_upgrade_test.sh`, `execute_upgrade_test.sh`,
  `keyrepo_upgrade.sh`, `create_partition.sh`, `clr_factory_dat_zv900.sh`,
  `clear_log.sh`, `test_emmc.sh`, `mmc_stress_test.sh`, `aging_test.sh`,
  `test_*.sh`, `setenforce`.
- Never write to `/dev/block`, `/system`, `/vendor`, `/cali`, `/factory_data`,
  eFuse, RPMB (`mmcblk0rpmb`), or `/vendor/modem_firmware`.
- Never create `/data/dji/cfg/clean_log_en` or `/data/dji/amt/state` with
  `aging_test`, `aging_test_local`, `link`, or `aging_test_full_cam`.
- Never bulk-read or write `/dev/mem` or `/dev/fmem`; only the single aligned
  `0x12c85b4` word.
- Never send DUML `00/0b`, `00/45`, `00/47`, `00/07`, `00/96`, `00/41`, `00/28`,
  `00/df`, `00/30`, `00/50`, `00/70`, `00/f4`, `07/0e`, any `10/*`, or commands
  named `set`, `switch`, `execute`, `terminate`, `start`, `control`, `delete`,
  `lock`, `preempt`.
- While diagnostic mode is active (`/data/enable_uvc` present), the official
  updater cannot see the goggles. Remove the marker and reboot for updates.
