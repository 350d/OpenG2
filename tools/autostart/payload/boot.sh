#!/system/bin/sh
# OpenG2 autostart payload. Runs as root on every boot (Option B).
#
# By the time this runs the boot command has already flipped SELinux to
# permissive, so file execution from /data is allowed. Put your own startup
# actions in the USER SECTION below. Keep it idempotent and non-blocking;
# anything slow should be backgrounded (`... &`) so boot is not stalled.

set -u

OG2_DIR=/data/local/tmp/og2
LOG="$OG2_DIR/boot.log"

{
    echo "=== OpenG2 autostart $(date 2>/dev/null) up=$(cut -d' ' -f1 /proc/uptime 2>/dev/null) ==="
    echo "uid=$(id -u 2>/dev/null) ctx=$(cat /proc/self/attr/current 2>/dev/null) enforce=$(/sbin/busybox devmem 0x12c85b4 32 2>/dev/null)"

    # --- USER SECTION --------------------------------------------------------
    # Example: inject the DisplayPort hook into the live dji_glasses process.
    #   PID=$(pidof dji_glasses)
    #   [ -n "$PID" ] && /data/local/tmp/inject "$PID" /data/local/tmp/dp_hook.so
    #
    # Example: keep root ADB up for an external companion.
    #   [ -f /data/enable_uvc ] || : > /data/enable_uvc
    # -------------------------------------------------------------------------

} >> "$LOG" 2>&1
