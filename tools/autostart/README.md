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
