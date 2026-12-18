#!/usr/bin/env bash
# Remove the OpenG2 autostart (Option B) and return the goggles to stock.
# Disarms the /cache trigger and deletes the payload. The kernel/boot chain was
# never modified, so this fully reverses the install.
set -euo pipefail

ADB=${ADB:-adb}
SERIAL=${SERIAL:-}
SEL=()
[ -n "$SERIAL" ] && SEL=(-s "$SERIAL")

DEV=/data/local/tmp/og2
UT=/cache/upgrade_test

"$ADB" "${SEL[@]}" wait-for-device

echo ">> disarming trigger"
# Delete our block; strip only our tag so any other upgrade_test state is kept.
"$ADB" "${SEL[@]}" shell "
    rm -f $UT/UP_INFO_BLK_UP_TEST_SAVED_CMD
    if [ -f $UT/upgrade_info ]; then
        grep -v '^client_saved_cmd_size:' $UT/upgrade_info > $UT/.ui.tmp 2>/dev/null || true
        mv -f $UT/.ui.tmp $UT/upgrade_info 2>/dev/null || rm -f $UT/upgrade_info
    fi
    rm -rf $DEV
    sync
    echo done
"
echo ">> uninstalled"
