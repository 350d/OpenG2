# Injecting a hook into dji_glasses

The goggles render the OSD inside `dji_glasses`, which `init` launches in the
`u:r:dji_glasses:s0` SELinux domain. To read what it does — for example the raw
MSP DisplayPort `attr` byte before the goggles mask it — you run code inside
that process. The usual Android preload paths do not work here; a runtime
`ptrace` + `dlopen` does.

The code is in [tools/displayport-hook](../tools/displayport-hook):
`inject.c` (loader), `dp_hook.c` (the hook), `hookkit.h` (the detour helper),
`build.sh`. Tested on V01.14, build 10.00.81.84.

## Why LD_PRELOAD / wrap.<svc> does not load

`init` reads `wrap.<service>` only on a `userdebug`/`ro.debuggable=1` build, and
even where it honours it the preload is dropped: `dji_glasses` is spawned across
a SELinux domain transition, which sets `AT_SECURE`, and the linker ignores
`LD_PRELOAD` for an `AT_SECURE` process. So the `.so` never maps. Restarting
`dji_glasses` by hand with the preload does not help either — started outside
`init` it has none of its sockets, namespaces or environment and exits at once.

So the library has to go into the **already-running** process.

## The loader: ptrace + remote dlopen

`inject <pid> <abs_so_path>` (`inject.c`):

1. `PTRACE_ATTACH` the live `dji_glasses`.
2. Find `dlopen` in the target: take our own `dlopen` offset within `libdl.so`
   and rebase it onto the target's `libdl` base from `/proc/<pid>/maps` — same
   `/system` file, same offset.
3. Write the `.so` path into the target's stack red-zone with
   `process_vm_writev`.
4. Set `x0 = path`, `x1 = RTLD_NOW`, `pc = dlopen`, `LR = 0`, continue. The call
   returns to address `0` → `SIGSEGV`, which the loader catches; `x0` then holds
   the `dlopen` handle.
5. Restore the saved registers and detach. `dji_glasses` keeps running with the
   library — and its constructor hook — loaded.

No `memfd` is used, so this avoids the kernel path that crashes off-the-shelf
dynamic instrumentation on this `4.9-rt` kernel. The loader patches no target
code itself; the loaded `.so` installs its own in-process hook.

## The requirement: SELinux permissive

Cross-domain `ptrace` is denied while the kernel is enforcing. Flip
`selinux_enforcing` first — see
[selinux-permissive.md](selinux-permissive.md) — then the attach succeeds. A
reboot reverts both the flag and the injected library, so re-apply after each
boot.

## The hook

`dp_hook.c` intercepts `DisplayPortProcess` in `libapp_util.so` and logs each
`WRITE_STRING` with its raw `attr` (at `buf+0x17`, before the `& 3`), to
`/data/local/tmp/dp_hook.log`. It reads, it does not change the goggles' output.

Two details that matter on this firmware:

- **Address bias.** Patch at `maps_base - 0x7000 + vaddr`, not
  `maps_base + vaddr`: `libapp_util`'s first executable `LOAD` segment has
  `p_vaddr 0x7000` at file offset 0. Get it wrong and the detour lands past the
  function and never fires. Recompute per library with `llvm-readelf -l`.
- **No executable anonymous memory.** The 16 bytes overwritten at the entry are
  kept in a naked in-`.text` slot (already `R-X`, file-backed) that jumps back
  to `target+16`, and both patches go through `/proc/self/mem`. So the hook
  needs no `mprotect(PROT_EXEC)` on an anonymous page. The entry's first 16
  bytes here are `sub sp,..` + 3× `stp`, all PC-independent and safe to move.

## Run

```
# on the goggles, as root, with SELinux already permissive
pid=$(pidof dji_glasses)
./inject "$pid" /data/local/tmp/dp_hook.so
# feed the goggles an OSD from the FC, then:
cat /data/local/tmp/dp_hook.log
```

Only on goggles you own. See [SECURITY.md](../SECURITY.md).
