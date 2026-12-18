# On-device autostart (Option B)

Fully on-device, reversible boot-time code execution on DJI Goggles 2 (V01.14),
with no external host and no flash writes. Background and the comparison of all
four triggers: [../../docs/autostart-and-persistence.md](../../docs/autostart-and-persistence.md).

## How it works

DJI's own boot runs, on every start:

```
start_dji_system.sh  ->  start_upgrade_test.sh -s -r  ->  upgrade_test load_cmd
```

`load_saved_cmd` reads the tag `client_saved_cmd_size`, reads the block
`UP_INFO_BLK_UP_TEST_SAVED_CMD`, **deletes both**, then `system()`s the command
as root. We place that pair under `/cache/upgrade_test/`. The command:

1. `devmem 0x12c85b4 32 0` — SELinux permissive (the `start_dji_system` domain
   already holds `kmem_device` access, so no helper is needed);
2. runs `payload/boot.sh` — your startup actions;
3. runs `payload/rearm.sh` — rewrites the `/cache` pair, because the trigger is
   one-shot.

The payload and the re-arm helper live on `/data` (`/data/local/tmp/og2`), which
survives reboots. Only the consumed trigger lives on `/cache`, so a `/cache`
wipe just disarms autostart (fail-safe) — re-run `install.sh` to re-arm.

Verified end-to-end on V01.14: the command runs as **root (uid 0)** in the
`u:r:start_dji_system:s0` domain at ~5 s uptime; its first step flips SELinux to
permissive, so the payload and re-arm run as unconfined root. The re-arm proves
self-sustaining across repeated reboots.

### NVM format (the subtle part)

`libupgrade_common.so` stores the tag in `upgrade_info` as a pair of lines and
the command as a raw block file:

```
# /cache/upgrade_test/upgrade_info
upgrade_tag:client_saved_cmd_size
value:0x7c                      <- byte length of the block, in HEX

# /cache/upgrade_test/UP_INFO_BLK_UP_TEST_SAVED_CMD
<raw command bytes>
```

The size **must be hex** (`0x..`): `upgrade_info_get_int_tag` parses it base-0,
so a decimal value is read as the wrong size and `load_saved_cmd` ends up running
`system("")` — nothing happens, yet the tag/block are still consumed, which looks
exactly like a working trigger that does nothing. `rearm.sh` writes the hex form.

`ut_arm.c` is an optional helper that arms via the library's own
`upgrade_info_init` / `set_int_tag` / `save_block`, guaranteeing the format
without hand-writing files. Pure-shell `rearm.sh` is enough for normal use;
`ut_arm` is the reference / fallback. Build it with the NDK like the other tools.

## Use

Goggles must be in root ADB (the `/data/enable_uvc` marker; see Option A in the
doc). Then:

```sh
./install.sh                 # push payload + arm
# edit payload/boot.sh USER SECTION, re-run install.sh to update
./uninstall.sh               # disarm + remove, back to stock
```

`SERIAL=<id> ./install.sh` targets one of several attached devices;
`ADB=/path/to/adb` overrides the adb binary.

Boot log: `/data/local/tmp/og2/boot.log`.

## Safety

Writes only to `/data` and `/cache`. Never runs the factory `start_upgrade_test.sh`
/ `execute_upgrade_test.sh` itself — it only places the files the existing boot
invocation reads. Obeys every rule in [../../SECURITY.md](../../SECURITY.md).
