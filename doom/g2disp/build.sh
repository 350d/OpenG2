#!/usr/bin/env bash
# Build the bionic helpers for Doom on the DJI Goggles 2:
#   g2feed.so - LD_PRELOAD display feeder (pipe -> GRAPH0 via test_disp)
#   g2play    - audio player (pipe -> PCM device via libtinyalsa)
#
# Requires the Android NDK and local copies of two libraries pulled from the
# device's /system/lib64 (they are NOT redistributed here):
#   libduml_hal.so   (for linking g2feed against the duss HAL symbols)
#   libtinyalsa.so   (for linking g2play against the pcm_* symbols)
#
# Usage:
#   NDK=/path/to/android-ndk/toolchains/llvm/prebuilt/<host>/bin \
#   DJILIB=/path/to/dir/with/the/pulled/.so/files \
#   bash build.sh
set -e
: "${NDK:?set NDK to <ndk>/toolchains/llvm/prebuilt/<host>/bin}"
: "${DJILIB:?set DJILIB to a dir holding libduml_hal.so + libtinyalsa.so pulled from the device /system/lib64}"
CC="$NDK/aarch64-linux-android24-clang"

"$CC" -O2 -fPIC -shared g2feed.c -o g2feed.so -ldl -Wl,--allow-shlib-undefined
"$CC" -O2 -Wall g2play.c -o g2play \
    -L"$DJILIB" -ltinyalsa -Wl,--allow-shlib-undefined -Wl,-rpath-link,"$DJILIB"

echo "built g2feed.so + g2play"
file g2feed.so g2play
