#!/usr/bin/env bash
# g2shot.sh — grab a screenshot from DJI Goggles 2 over USB (ADB), no UVC.
# Uses the display driver writeback/video plane via /proc/display, pulls it,
# and converts to an image with ffmpeg. Read-only on the device except a
# temp dump in /blackbox (removed after).
#
# Planes:  7 = full screen (video + OSD, RGB)   [default]
#          4 = video only, no OSD (NV12, padded stride 2048)
#          5 = OSD/gfx overlay only (ARGB)
#
# Usage:   ./g2shot.sh [-p 4|5|7] [-o out.jpg] [-s SERIAL] [-k] [-O]
#   -o  output file (default: g2shot_<plane>_<timestamp>.jpg next to cwd)
#   -s  adb serial (default: 987654321ABCDEF, or $G2_SERIAL)
#   -k  keep the raw plane dump beside the image
#   -O  open the image when done (macOS `open`)
set -euo pipefail

PLANE=7
OUT=""
SERIAL="${G2_SERIAL:-987654321ABCDEF}"
KEEP=0
OPEN=0
while getopts "p:o:s:kO" o; do case "$o" in
  p) PLANE="$OPTARG";; o) OUT="$OPTARG";; s) SERIAL="$OPTARG";;
  k) KEEP=1;; O) OPEN=1;; *) exit 2;; esac; done

command -v adb >/dev/null    || { echo "adb not found" >&2; exit 1; }
command -v ffmpeg >/dev/null || { echo "ffmpeg not found" >&2; exit 1; }
[ "$(adb -s "$SERIAL" get-state 2>/dev/null)" = device ] || {
  echo "goggles ($SERIAL) not connected via adb" >&2; exit 1; }

TS=$(date +%Y%m%d_%H%M%S)
[ -n "$OUT" ] || OUT="g2shot_p${PLANE}_${TS}.jpg"
RAW="${OUT%.*}.bin"
DEV=/blackbox/g2shot_$$.bin

adb -s "$SERIAL" shell "rm -f $DEV; echo 'dumpframe,vop=0,plane=${PLANE},num=1,path=${DEV}' > /proc/display/testcmd" >/dev/null
sleep 0.4
SZ=$(adb -s "$SERIAL" shell "wc -c < $DEV" 2>/dev/null | tr -d '\r ')
[ "${SZ:-0}" -gt 0 ] || { echo "dump failed (plane $PLANE produced no data)" >&2; exit 1; }
adb -s "$SERIAL" pull "$DEV" "$RAW" >/dev/null
adb -s "$SERIAL" shell "rm -f $DEV" >/dev/null

case "$PLANE" in
  4)  # video-only: NV12 with padded stride 2048 -> read as 2048-wide, crop to 1920
      ffmpeg -hide_banner -loglevel error -y -f rawvideo -pixel_format nv12 \
        -video_size 2048x1080 -i "$RAW" -frames:v 1 -vf crop=1920:1080:0:0 "$OUT" ;;
  *)  # plane 7 (wrb) / 5 / 6: 32-bit RGB, byte order bgra, 1920x1080
      ffmpeg -hide_banner -loglevel error -y -f rawvideo -pixel_format bgra \
        -video_size 1920x1080 -i "$RAW" -frames:v 1 "$OUT" ;;
esac

[ "$KEEP" = 1 ] || rm -f "$RAW"
echo "$OUT  (${SZ} bytes raw, plane ${PLANE})"
[ "$OPEN" = 1 ] && open "$OUT" || true
