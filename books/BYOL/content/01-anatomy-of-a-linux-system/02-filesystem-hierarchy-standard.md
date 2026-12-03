---
title: The Filesystem Hierarchy Standard and Its Variants
---

# The Filesystem Hierarchy Standard and Its Variants

A Linux root filesystem separates read-only vendor binaries, host-local configuration, mutable runtime state, and kernel-exposed virtual filesystems into predictable mount points. While the **Filesystem Hierarchy Standard (FHS 3.0)** defines the traditional contract expected by POSIX software, modern distributions have converged on **Usr-Merge** and are increasingly adopting stateless, immutable layouts where `/usr` is cryptographically sealed and `/etc` and `/var` are provisioned dynamically.

![Linux FHS and Usr-Merge architecture](../../images/diagram-linux-fhs-usrmerge.svg)

## Classical FHS 3.0 vs. Usr-Merge

Historically, Unix and early Linux systems split binaries and libraries across `/` (`/bin`, `/sbin`, `/lib`, `/lib64`) and `/usr` (`/usr/bin`, `/usr/sbin`, `/usr/lib`, `/usr/lib64`). That split existed because 1970s–1990s servers mounted `/usr` from a separate, slower disk or NFS share after single-user recovery tools in `/bin` and `/sbin` had already run.

In modern Linux systems, an `initramfs` mounts both `/` and `/usr` before PID 1 starts. Maintaining duplicate directory trees created persistent operational bugs:

- Hardcoded shebangs (`#!/bin/awk` vs. `#!/usr/bin/awk`) broke across distributions.
- Early-boot `udev` rules failed when a helper in `/lib/udev` linked against a library in `/usr/lib` before `/usr` was mounted.
- Package managers had to track symlinks and file moves across `/bin` and `/usr/bin` manually.

**Usr-Merge** resolves this by consolidating all vendor-supplied binaries and libraries under `/usr` and replacing the top-level directories with relative symlinks:

```text
/bin   -> usr/bin
/sbin  -> usr/sbin
/lib   -> usr/lib
/lib64 -> usr/lib64   # On x86_64 and other 64-bit multilib architectures
```

> [!IMPORTANT]
> When constructing a new distribution in 2025–2026, build with **Usr-Merge** from day one. Nearly all major distributions (Debian 12+, Fedora, Arch, openSUSE) and upstream `systemd` require `/usr`-merged layouts; unmerged `/bin` and `/lib` directories are deprecated in `systemd` v255+.

Some distributions (including Arch Linux and Fedora 42+) also merge `/usr/sbin` into `/usr/bin` (`/usr/sbin -> bin`), eliminating the artificial distinction between administrative and regular user binaries.

## Virtual, Runtime, and Persistent Filesystems

A bootable root filesystem contains empty mount-point directories that the kernel and PID 1 populate at boot. Mixing up persistent disk paths and virtual/ephemeral paths is a common source of broken images:

| Path | Backing Type | Lifecycle | Purpose |
| :--- | :--- | :--- | :--- |
| `/proc` | `procfs` (virtual) | Kernel-generated | Process table (`/proc/<pid>`), sysctl knobs (`/proc/sys`), memory/CPU info |
| `/sys` | `sysfs` (virtual) | Kernel-generated | Kernel device tree, drivers, cgroups (`/sys/fs/cgroup`), EFI vars |
| `/dev` | `devtmpfs` | Kernel + `udev` | Block devices, TTYs, `/dev/null`, `/dev/urandom` |
| `/run` | `tmpfs` (RAM) | Ephemeral (per-boot) | PID files, sockets (`/run/systemd`, `/run/dbus`), early-boot state |
| `/tmp` | `tmpfs` or disk | Ephemeral | Scratch files; cleared on reboot when backed by `tmpfs` |
| `/etc` | Persistent disk | Host-local | Machine-specific configuration (`/etc/fstab`, `/etc/machine-id`, network profiles) |
| `/var` | Persistent disk | Mutable runtime | Logs (`/var/log`), databases, package caches, container layers |
| `/usr` | Persistent (often RO) | Vendor-supplied | Executables, shared libraries, kernel modules (`/usr/lib/modules`), docs |

## Modern Stateless and Immutable Layouts (2025–2026)

In cloud images, containers, and atomic desktop/server OSes (`bootc`, OSTree, `systemd-sysupdate`), `/usr` is treated as a single, immutable vendor artifact—often formatted as a read-only `squashfs` or `erofs` image protected by `dm-verity`.

This architectural shift enforces a clean separation of state:

- **Stateless `/etc` and Factory Defaults:** Packages install default configs in `/usr/share/factory/etc` or `/usr/lib/<tool>/` rather than overwriting `/etc`. On first boot—or after a factory reset—`systemd-tmpfiles` and `systemd-sysusers` populate `/etc/passwd`, `/etc/group`, and default symlinks into an empty `/etc` and `/var`.
- **Immutable `/usr`:** Tools never write directly to `/usr/bin` or `/usr/lib` on a live system. Updates replace the entire `/usr` tree (or the whole rootfs slot in an A/B partition scheme) atomically.
- **Non-FHS Alternatives:** Functional distributions like NixOS intentionally break FHS outside `/bin/sh` and `/usr/bin/env`. Every package lives in `/nix/store/<hash>-<name>-<version>/`, eliminating shared-library collisions at the cost of requiring wrapper scripts or `patchelf` for prebuilt third-party binaries.

## Inspecting and Validating a Rootfs Layout

Before packing a staging rootfs into a tarball, `squashfs`, or disk image, verify that Usr-Merge symlinks are intact, relative (not absolute), and that no broken symlinks or missing ELF interpreters exist:

```bash
#!/usr/bin/env bash
set -euo pipefail

SYSROOT="${1:?Usage: $0 <path-to-sysroot>}"

echo "=== Checking Usr-Merge Symlinks ==="
for dir in bin sbin lib lib64; do
  path="$SYSROOT/$dir"
  if [ -L "$path" ]; then
    target=$(readlink "$path")
    echo "OK: /$dir -> $target"
    if [[ "$target" == /* ]]; then
      echo "WARN: /$dir uses an absolute symlink ($target); prefer relative (usr/$dir)"
    fi
  elif [ -d "$path" ]; then
    echo "WARN: /$dir is a real directory, not a Usr-Merge symlink"
  else
    echo "INFO: /$dir not present"
  fi
done

echo "=== Checking for Broken Symlinks ==="
find "$SYSROOT" -xtype l -print
```

## Common Layout Failure Modes

- **Absolute Symlinks Breaking `chroot` and Sysroots:** Creating `/lib -> /usr/lib` instead of `/lib -> usr/lib` works on a booted root, but inside `chroot "$SYSROOT"` or during cross-compilation, `/usr/lib` resolves against the *host* filesystem or fails completely. Always use relative symlinks for top-level Usr-Merge links.
- **Archive Extraction Clobbering Symlinks:** Extracting a legacy `.tar` archive that contains `./bin/busybox` as a directory entry over a Usr-Merged rootfs can replace the `/bin -> usr/bin` symlink with a real directory, splitting the filesystem and hiding existing binaries. Pass `--keep-directory-symlink` to GNU `tar` when extracting into a merged sysroot.
- **Missing `/bin/sh`:** POSIX `system()`, `popen()`, and thousands of build scripts invoke `/bin/sh` directly. Even on non-FHS distributions, omitting `/bin/sh` causes immediate boot and script failures.

To see how real distributions implement these layouts, read [Case Study: Comparing Layouts](04-case-study-comparing-layouts.md). For assembling the target rootfs in practice, see [Core Packages into Target Rootfs](../13-capstone-project/05-core-packages-into-target-rootfs.md) and [Functional Store and Generations](../14-declarative-nixos-distribution/01-functional-store-and-generations.md).
