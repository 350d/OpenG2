<p align="center">
  <img src="assets/banner.jpg" alt="Open G2" width="100%">
</p>

# OpenG2 — post-root notes (fork)

A fork of [unRealityWorks/OpenG2](https://github.com/unRealityWorks/OpenG2),
the root for the DJI Goggles 2 (`ZV900`). The root procedure, the host tooling,
and the safety rules live upstream; read its [SECURITY.md](SECURITY.md) before
running anything.

This fork keeps only what it adds: notes taken after root, on goggles I own, on
firmware **V01.14** (`ro.dji.build.version` 10.00.81.84, built 2025-02-26).

## What is here

| | |
|---|---|
| SELinux permissive from the root shell | **Works.** One word of kernel memory; reverts on reboot. [docs/selinux-permissive.md](docs/selinux-permissive.md) |
| Covert channel in the MSP DisplayPort attr byte | **Works, characterised.** 6 bits per OSD string, FC → O3 → goggles, ~260 B/s at 12 Hz. [docs/covert-displayport-attr.md](docs/covert-displayport-attr.md) |
| Injecting a hook into `dji_glasses` | **Works.** ptrace + remote `dlopen` into the live process; minimal injector and DisplayPort hook. [docs/inject-hook.md](docs/inject-hook.md) |
| Autostarting custom scripts at boot | **Mapped.** Four native triggers compared; no flash patch is possible, but DJI's own `upgrade_test load_cmd` gives a reversible on-device autostart. [docs/autostart-and-persistence.md](docs/autostart-and-persistence.md) |

> Only on goggles you own. See [SECURITY.md](SECURITY.md).
