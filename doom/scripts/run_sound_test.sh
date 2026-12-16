#!/bin/bash
# Verify the SFX mixer emits S16 stereo PCM to a reader (stands in for tinyplay).
cd "$(dirname "$0")/doomgeneric/doomgeneric" || exit 1
rm -f /tmp/aud.fifo /tmp/aud.raw; mkfifo /tmp/aud.fifo
timeout 10 cat /tmp/aud.fifo > /tmp/aud.raw &
sleep 0.3
export DOOM_FB_PIPE=/dev/null
export DOOM_AUDIO_PIPE=/tmp/aud.fifo
timeout 9 qemu-aarch64-static ./doomg2 -iwad ${WAD:-freedoom1.wad} > /tmp/dl.txt 2>&1
wait 2>/dev/null
echo "== captured PCM =="; ls -l /tmp/aud.raw
python3 -c "import os;s=os.path.getsize('/tmp/aud.raw');print(f'bytes={s}  ~seconds@11025/stereo/16bit={s/44100.0:.1f}  -> mixer_emitting={s>0}')"
rm -f /tmp/aud.fifo /tmp/aud.raw
