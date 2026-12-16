#!/system/bin/sh
# Run Doom on the DJI Goggles 2 panel via the g2feed LD_PRELOAD into stock test_disp.
# Prereq: full DJI stack has run this boot (panel powered). We stop only the
# compositor (keeps the LCD lit), let test_disp own GRAPH0, and feed Doom frames.
set -u
cd /data/local/tmp   # doomg2 writes .default.cfg / .savegame in CWD; must be writable
BIN=/data/local/tmp/doomg2
WAD=${DOOM_WAD:-/data/local/tmp/doom1.wad}   # original id Software shareware by default
FEED=/data/local/tmp/g2feed.so
CFG=/data/local/tmp/og2/rung_doom.json
DDIR=/data/local/tmp/og2
PIPE=/data/doom.pipe
AUD=/data/doom.audio

echo "[g2doom] cleanup any previous run..."
pkill -9 doomg2 2>/dev/null
pkill -9 test_disp 2>/dev/null
rm -f "$PIPE" "$AUD"

echo "[g2doom] stop compositor (panel stays lit)..."
stop dji_arhome 2>/dev/null; stop dji_glasses 2>/dev/null; stop dji_media_server 2>/dev/null
sleep 1

mkfifo "$PIPE"; mkfifo "$AUD"

echo "[g2doom] start test_disp with g2feed preload (owns GRAPH0)..."
LD_LIBRARY_PATH=/system/lib64 LD_PRELOAD="$FEED" G2FEED_PIPE="$PIPE" \
  /system/bin/test_disp -t "$CFG" -s 1 -d "$DDIR" > /data/local/tmp/og2/feed.log 2>&1 &
TD=$!
sleep 2   # let it acquire plane + show seed card + start feeder thread

TP=""
if [ "${G2_NOAUDIO:-0}" = "1" ]; then
  echo "[g2doom] audio DISABLED (G2_NOAUDIO=1)"
  echo "[g2doom] launch DOOM (writes frames to $PIPE)..."
  DOOM_FB_PIPE="$PIPE" "$BIN" -iwad "$WAD"
else
  echo "[g2doom] enable amps/volumes + audio (g2play card0 dev0)..."
  tinymix 'Smart PA 0x58' 1 >/dev/null 2>&1
  tinymix 'Smart PA 0x5b' 1 >/dev/null 2>&1
  tinymix 'Digital Playback Volume' 207 207 >/dev/null 2>&1
  tinymix 'Headphone Volume' 6 6 >/dev/null 2>&1
  LD_LIBRARY_PATH=/system/lib64 /data/local/tmp/g2play "$AUD" > /data/local/tmp/og2/g2play.log 2>&1 &
  TP=$!
  sleep 1   # let g2play attach as reader before Doom's sound init opens the writer
  echo "[g2doom] launch DOOM (writes frames to $PIPE)..."
  DOOM_FB_PIPE="$PIPE" DOOM_AUDIO_PIPE="$AUD" "$BIN" -iwad "$WAD"
fi

echo "[g2doom] doom exited; cleanup..."
kill "$TP" 2>/dev/null
pkill -9 test_disp 2>/dev/null
rm -f "$PIPE" "$AUD"
echo "[g2doom] restore UI:  start dji_media_server; start dji_glasses; start dji_arhome"
