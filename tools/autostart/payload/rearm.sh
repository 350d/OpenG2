#!/system/bin/sh
# OpenG2 autostart: re-arm the one-shot upgrade_test trigger for the next boot.
#
# upgrade_test's load_saved_cmd deletes the tag and block before it runs the
# command, so the trigger fires exactly once. This script rewrites the pair, so
# running it as the last step of every boot command keeps autostart alive.
#
# It writes only to /cache/upgrade_test/ (the formattable cache partition) and
# never touches /system, /vendor, the boot chain, or any factory partition.

set -u

OG2_DIR=/data/local/tmp/og2
UT=/cache/upgrade_test

# The command upgrade_test runs as root on the next boot. It must:
#   1. flip SELinux to permissive (start_dji_system holds kmem_device access),
#   2. run the user payload,
#   3. re-arm itself for the boot after that.
CMD="/sbin/busybox devmem 0x12c85b4 32 0; /system/bin/sh $OG2_DIR/boot.sh; /system/bin/sh $OG2_DIR/rearm.sh"

mkdir -p "$UT" 2>/dev/null

# Block: raw command bytes, no trailing newline (load_saved_cmd null-terminates).
printf '%s' "$CMD" > "$UT/UP_INFO_BLK_UP_TEST_SAVED_CMD"
N=$(wc -c < "$UT/UP_INFO_BLK_UP_TEST_SAVED_CMD" | tr -d ' ')

# Tag store: preserve any other tags, (re)set only client_saved_cmd_size.
TAGS="$UT/upgrade_info"
TMP="$UT/.upgrade_info.og2.tmp"
: > "$TMP"
if [ -f "$TAGS" ]; then
    grep -v '^client_saved_cmd_size:' "$TAGS" >> "$TMP" 2>/dev/null || true
fi
printf 'client_saved_cmd_size:%s\n' "$N" >> "$TMP"
mv -f "$TMP" "$TAGS"

sync
echo "og2 autostart armed: size=$N cmd=[$CMD]"
