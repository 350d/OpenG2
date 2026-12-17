#!/bin/sh
# Build the injector and the DisplayPort hook with the Android NDK.
# Set NDK to your install; API 28 (Android 9) matches the goggles.
set -e
: "${NDK:=$HOME/Library/Android/sdk/ndk/28.2.13676358}"
CC=$(ls "$NDK"/toolchains/llvm/prebuilt/*/bin/aarch64-linux-android28-clang | head -1)

"$CC" -O2 -s        -o inject    inject.c
"$CC" -O2 -shared -fPIC -s -o dp_hook.so dp_hook.c
echo "built: inject, dp_hook.so"
