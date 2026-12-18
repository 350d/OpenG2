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

# Tag store. libupgrade_common.so parses pairs of lines
#   upgrade_tag:<name>
#   value:<val>
# and upgrade_info_get_int_tag reads the value with strtol base 0, so the size
# MUST be written in hex (0x..). A decimal value parses as the wrong size and
# load_saved_cmd runs system("") (this was the one subtle format trap).
printf 'upgrade_tag:client_saved_cmd_size\nvalue:0x%x\n' "$N" > "$UT/upgrade_info"

sync
echo "og2 autostart armed: size=$N (0x$(printf '%x' "$N")) cmd=[$CMD]"
