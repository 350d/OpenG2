# SELinux: permissive from the root shell

Root lands in the `u:r:su:s0` domain with the kernel still enforcing, so
`ptrace`, writes to `/proc/<pid>/mem`, and loading code into another process
are denied. One word of kernel memory turns enforcement off for the whole
system.

## The flag

The kernel keeps SELinux enforcement in a single integer, `selinux_enforcing`.
On V01.14 (`ro.dji.build.version` 10.00.81.84, built 2025-02-26) that integer
sits at physical address `0x12c85b4`. KASLR is off on this build, so the
address is the same across reboots.

```
# read it: 1 = enforcing, 0 = permissive
/sbin/busybox devmem 0x12c85b4 32
# turn enforcement off, system-wide
/sbin/busybox devmem 0x12c85b4 32 0
```

`getenforce` then reports `Permissive`, and `ptrace` and injection work. The
flag is global kernel state, not a property of any one process, so it stays off
while `dji_glasses` or any other service restarts.

## It reverts on reboot

The write changes live memory only. A reboot brings the flag back to enforcing;
re-apply it after each boot. No partition is touched, and nothing here writes to
storage.

## Why this is not a brick vector

This is one aligned 32-bit word at a fixed address inside the kernel's own
mapped data, not a scan or a bulk copy of `/dev/mem`. The fatal case in
[SECURITY.md](../SECURITY.md) ("Raw memory") is reading or writing an address
the kernel has **not** mapped; `selinux_enforcing` is always mapped. Write only
this address, and only the two values above.

## Other firmware

The address is specific to the build. On another firmware, locate
`selinux_enforcing` for that build rather than reusing `0x12c85b4` — its
kernel-virtual address is in `/proc/kallsyms` where that is readable. Always
confirm with a read (`... 32`) before writing: the value must be `0x1` on a
freshly booted, enforcing system.
