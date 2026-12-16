#!/bin/bash
# qemu smoke test (light): confirm it runs without crashing (frames -> /dev/null).
cd "$(dirname "$0")/doomgeneric/doomgeneric" || exit 1
export DOOM_FB_PIPE=/dev/null
timeout 8 qemu-aarch64-static ./doomg2 -iwad ${WAD:-freedoom1.wad} > /tmp/dl.txt 2>&1
echo "exit $? (124 = ran the full 8s = no crash)"
echo "== crash check =="; grep -iE 'segmentation|segfault|abort|core dumped|qemu: uncaught|Assertion' /tmp/dl.txt || echo "  (none)"
echo "== stderr/stdout tail =="; tail -8 /tmp/dl.txt
