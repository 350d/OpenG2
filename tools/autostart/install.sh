#!/usr/bin/env bash
# Install the OpenG2 on-device autostart (Option B: upgrade_test load_cmd).
#
# Pushes the payload to /data/local/tmp/og2 (persistent) and arms the one-shot
# /cache/upgrade_test trigger. Requires the goggles in root-ADB mode:
# the /data/enable_uvc marker makes them boot into `uvc,bulk,adb` with adbd
# running as u:r:su:s0 (see docs/autostart-and-persistence.md, Option A step 1).
#
# Only on goggles you own. Writes to /data and /cache only; nothing on the boot
# chain, /system, /vendor, or any factory partition is touched. Reversible with
# uninstall.sh.
set -euo pipefail

ADB=${ADB:-adb}
SERIAL=${SERIAL:-}
SEL=()
[ -n "$SERIAL" ] && SEL=(-s "$SERIAL")

HERE=$(cd "$(dirname "$0")" && pwd)
DEV=/data/local/tmp/og2

echo ">> waiting for device (root ADB, 2ca3:0021)..."
"$ADB" "${SEL[@]}" wait-for-device

echo ">> pushing payload to $DEV"
"$ADB" "${SEL[@]}" shell "mkdir -p $DEV"
"$ADB" "${SEL[@]}" push "$HERE/payload/boot.sh"  "$DEV/boot.sh"  >/dev/null
"$ADB" "${SEL[@]}" push "$HERE/payload/rearm.sh" "$DEV/rearm.sh" >/dev/null

echo ">> arming /cache/upgrade_test trigger"
"$ADB" "${SEL[@]}" shell "/system/bin/sh $DEV/rearm.sh"

echo ">> verify"
"$ADB" "${SEL[@]}" shell "echo -n 'tag: '; cat /cache/upgrade_test/upgrade_info; \
    echo -n 'blk: '; cat /cache/upgrade_test/UP_INFO_BLK_UP_TEST_SAVED_CMD; echo"

cat <<'EOF'

Armed. Edit the USER SECTION of payload/boot.sh for your startup actions, then
re-run this script (or push boot.sh again) to update it. Reboot the goggles to
test; the boot log lands at /data/local/tmp/og2/boot.log.
EOF
