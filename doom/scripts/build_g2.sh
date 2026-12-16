#!/bin/bash
# Build doomgeneric for the DJI Goggles 2 (Eagle, static AArch64).
cd "$(dirname "$0")/doomgeneric/doomgeneric" || exit 1
# keep: our doomgeneric_g2.c + g2_sound_stub.c + the generic doom core.
# drop: every other platform backend and SDL/allegro sound/music.
SRC=$(ls *.c | grep -vE 'doomgeneric_(allegro|emscripten|win|xlib|sdl|soso|sosox|linuxvt)\.c|i_(sdl|allegro)(sound|music)\.c')
echo "== compiling $(echo "$SRC" | wc -w) files =="
aarch64-linux-gnu-gcc -std=gnu99 -O2 -static -static-libgcc -DNORMALUNIX -DLINUX -DFEATURE_SOUND \
  -DDOOMGENERIC_RESX=1920 -DDOOMGENERIC_RESY=1080 -I. \
  $SRC -lpthread -lm -o doomg2 > /tmp/doom_build.log 2>&1
echo "== link errors =="
grep -iE 'undefined reference|error:|collect2|ld returned|cannot find|multiple definition|fatal error' /tmp/doom_build.log | sort -u | head -60
echo "== result =="
if [ -f doomg2 ]; then ls -l doomg2; file doomg2; else echo "NO BINARY"; tail -20 /tmp/doom_build.log; fi
