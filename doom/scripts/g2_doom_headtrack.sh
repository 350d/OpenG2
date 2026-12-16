#!/system/bin/sh
# EXPERIMENTAL headtracker -> Doom turn feed.  yaw drift = turn.
# Usage (two adb shells):
#   (A)  sh /data/local/tmp/g2_doom_headtrack.sh      # start this first
#   (B)  DOOM_HEADTRACK_PIPE=/data/doom.ht sh /data/local/tmp/g2_doom_run.sh
# Needs head-tracking active and the dji_sys 'glass imu' log readable
# (logcat present, or /blackbox/system/system.log mirrored). If neither works,
# touch/buttons still play fine; this is a bonus.
HT=/data/doom.ht
rm -f "$HT"; mkfifo "$HT"
echo "[ht] feeding yaw/pitch to $HT (ctrl-c to stop)"
( logcat -b all DUSS5A:I '*:S' 2>/dev/null || tail -f /blackbox/system/system.log 2>/dev/null ) \
| while read line; do
    case "$line" in
      *glass\ imu\ yaw=*)
        y=${line#*yaw=}; y=${y%%,*}
        p=${line#*pitch=}; p=${p%%,*}
        echo "$y $p"
        ;;
    esac
  done > "$HT"
