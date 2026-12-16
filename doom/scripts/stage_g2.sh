#!/bin/bash
# Strip the G2 Doom binary, fetch a free WAD, and prep a qemu smoke test.
cd "$(dirname "$0")" || exit 1
D=doomgeneric/doomgeneric
echo "== strip =="
aarch64-linux-gnu-strip "$D/doomg2" 2>/dev/null; ls -l "$D/doomg2"
echo "== WAD (Freedoom, BSD) =="
if [ ! -f freedoom1.wad ]; then
  wget -q https://github.com/freedoom/freedoom/releases/download/v0.12.1/freedoom-0.12.1.zip -O freedoom.zip \
    && (unzip -o -j freedoom.zip 'freedoom-0.12.1/freedoom1.wad' -d . 2>/dev/null \
        || python3 -c "import zipfile,shutil; z=zipfile.ZipFile('freedoom.zip'); f=[n for n in z.namelist() if n.endswith('freedoom1.wad')][0]; open('freedoom1.wad','wb').write(z.read(f))") \
    && ls -l freedoom1.wad || echo "WAD FETCH FAILED"
else echo "freedoom1.wad present"; ls -l freedoom1.wad; fi
echo "== qemu-aarch64 =="
which qemu-aarch64-static >/dev/null 2>&1 || sudo apt-get install -y qemu-user-static >/dev/null 2>&1 || echo "(qemu install skipped/failed)"
which qemu-aarch64-static && qemu-aarch64-static --version | head -1 || echo "no qemu-aarch64-static"
