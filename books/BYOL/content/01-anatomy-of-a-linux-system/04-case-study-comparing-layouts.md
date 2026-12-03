---
title: 'Case Study: Comparing Debian, Arch, Alpine, and Fedora Layouts'
---

# Case Study: Comparing Debian, Arch, Alpine, and Fedora Layouts

Every major Linux distribution implements the Filesystem Hierarchy Standard (FHS) and the [essential component stack](03-essential-components.md), yet each arranges binaries, libraries, kernels, and package state differently on disk. Those layout choices reflect each distribution's priorities: Debian's multi-architecture co-installation, Arch's flat simplicity, Alpine's minimal musl footprint, and Fedora's immutable-ready `/usr` consolidation.

## High-Level Comparison

| Dimension | Debian (12/13) | Arch Linux | Alpine Linux | Fedora (41/42+) |
| :--- | :--- | :--- | :--- | :--- |
| **C Library** | `glibc` | `glibc` | `musl` | `glibc` |
| **`/usr`-merge** | Complete (`/bin`, `/sbin`, `/lib*` -> `usr/*`) | Complete (`/bin`, `/sbin`, `/lib*` -> `usr/*`) | Unmerged (`/bin`, `/lib` remain distinct) | Complete; Fedora 42 also merges `/usr/sbin` -> `/usr/bin` |
| **Library Path** | `/usr/lib/x86_64-linux-gnu` (multiarch) | `/usr/lib` (single-arch) | `/lib` and `/usr/lib` | `/usr/lib64` (64-bit) / `/usr/lib` (32-bit) |
| **Init System** | `systemd` | `systemd` | `OpenRC` | `systemd` |
| **Initramfs Tool** | `initramfs-tools` (or `dracut`) | `mkinitcpio` | `mkinitfs` | `dracut` |
| **Package DB** | `/var/lib/dpkg` | `/var/lib/pacman` | `/lib/apk/db` | `/var/lib/rpm` (or `/usr/lib/sysimage/rpm`) |

## `/usr`-Merge and Executable Directories

Historically, Unix split binaries between `/` (`/bin`, `/sbin`, `/lib`) for early single-user recovery and `/usr` (`/usr/bin`, `/usr/sbin`, `/usr/lib`) for mounted secondary storage. Because modern systems mount `/usr` inside the `initramfs` before PID 1 starts, that split became obsolete.

### Debian, Arch, and Fedora

- **Arch Linux** completed `/usr`-merge in 2013: `/bin`, `/sbin`, and `/usr/sbin` are all symlinks to `/usr/bin`, and `/lib` and `/lib64` are symlinks to `/usr/lib`. Every executable lives in a single flat `/usr/bin` directory.
- **Debian** completed its `/usr`-merge transition in Debian 12 (Bookworm) and enforced it in Debian 13 (Trixie) via `usrmerge` and `DEP-17` packaging rules. `/bin`, `/sbin`, `/lib`, and `/lib64` are symlinks to their `/usr/*` counterparts, though `/usr/bin` and `/usr/sbin` remain separate directories.
- **Fedora** pioneered `/usr`-merge in Fedora 17 and took the next step in Fedora 42 by merging `/usr/sbin` into `/usr/bin` (`sbin -> bin` symlink), eliminating the historic distinction between user and administrator binaries.

### Alpine Linux

Alpine intentionally keeps `/bin`, `/sbin`, `/lib`, and `/usr/bin`, `/usr/sbin`, `/usr/lib` as distinct directories. BusyBox applets populate `/bin` and `/sbin`, while installed packages place binaries in `/usr/bin` and `/usr/sbin`. This keeps the base BusyBox layer cleanly separated from optional packages and avoids symlink assumptions in small `initramfs` and container builds.

> [!WARNING]
> Scripts that hardcode `/bin/bash` or `/usr/bin/env` break across layouts when `/bin` is not merged or `bash` is absent. Alpine does not ship `bash` by default; portable scripts should target `#!/bin/sh`.

## Shared Library and Multiarch Paths

The biggest binary-level divergence across distributions is where shared libraries and the dynamic linker reside.

### Debian Multiarch Triplets

Debian places architecture-specific libraries in `/usr/lib/<triplet>/` (for example, `/usr/lib/x86_64-linux-gnu/libc.so.6` and `/usr/lib/aarch64-linux-gnu/libc.so.6`). This allows `amd64`, `arm64`, and `i386` libraries to coexist cleanly in the same root filesystem without directory collisions—a major advantage for cross-compilation and multi-arch containers.

### Fedora `lib64` vs Arch `lib`

Fedora follows the FHS convention for bi-arch systems: 64-bit libraries live in `/usr/lib64` and 32-bit libraries live in `/usr/lib`. Arch drops `lib64` entirely (`lib64 -> lib`), placing native 64-bit libraries directly in `/usr/lib` and optional 32-bit compatibility libraries in `/usr/lib32`.

### Alpine `musl` Unified Linker

In Alpine, the dynamic linker and the C library are the same file: `/lib/ld-musl-x86_64.so.1`, with `/usr/lib` holding additional shared libraries.

```text
Debian:  /lib/x86_64-linux-gnu/ld-linux-x86-64.so.2  -> /usr/lib/x86_64-linux-gnu/
Arch:    /lib64/ld-linux-x86-64.so.2                 -> /usr/lib/
Fedora:  /lib64/ld-linux-x86-64.so.2                 -> /usr/lib64/
Alpine:  /lib/ld-musl-x86_64.so.1                    (musl libc + dynamic linker)
```

Because `glibc` binaries request `/lib64/ld-linux-x86-64.so.2` in their `PT_INTERP` header while `musl` binaries request `/lib/ld-musl-x86_64.so.1`, dynamically linked binaries compiled on Debian/Fedora/Arch will not execute on Alpine without a compatibility layer (`gcompat`).

## Kernel, `/boot`, and Initramfs Layout

Each distribution also structures `/boot` and kernel image naming differently:

- **Debian**: Stores versioned kernels and initramfs images directly in `/boot` (`/boot/vmlinuz-6.12.0-amd64`, `/boot/initrd.img-6.12.0-amd64`), managed by `update-initramfs` (`initramfs-tools`) and `update-grub`. Symlinks `/vmlinuz` and `/initrd.img` often point to the latest pair.
- **Arch Linux**: Uses unversioned filenames in `/boot` (`/boot/vmlinuz-linux`, `/boot/initramfs-linux.img`, `/boot/initramfs-linux-fallback.img`) generated by `mkinitcpio` hooks, or builds Unified Kernel Images (UKIs) directly into `/efi/EFI/Linux/`.
- **Alpine Linux**: Places `/boot/vmlinuz-lts` and `/boot/initramfs-lts` (or `-virt`) generated by `mkinitfs`, plus `/boot/modloop-lts` (a SquashFS archive of kernel modules) on live/diskless installs.
- **Fedora**: Follows the Boot Loader Specification (BLS). Kernel packages install via `kernel-install` into `/boot/vmlinuz-<kver>` (or `/boot/EFI/Linux/` for UKIs) with per-kernel drop-in snippets in `/boot/loader/entries/<machine-id>-<kver>.conf` and `dracut`-generated `/boot/initramfs-<kver>.img`.

## Init System and Package State

### Service Definitions

Debian, Arch, and Fedora all use `systemd`:
- Vendor-shipped units live in `/usr/lib/systemd/system/` (Debian also uses `/lib/systemd/system/`, now merged into `/usr/lib`).
- Administrator overrides and enabled unit symlinks live in `/etc/systemd/system/`.

Alpine uses `OpenRC`:
- Init scripts live in `/etc/init.d/`.
- Runlevel symlinks (`sysinit`, `boot`, `default`, `shutdown`) live in `/etc/runlevels/`.

### Package Databases and Immutable Readiness

Package manager state historically lived under `/var/lib/` (`dpkg`, `pacman`, `rpm`). However, immutable and atomic distributions (such as Fedora Silverblue, Fedora CoreOS, and `bootc`-based images) mount `/usr` read-only and treat `/var` as per-host mutable state.

To keep the package database synchronized with the immutable `/usr` tree across OSTree or OCI image updates, Fedora moved its RPM database from `/var/lib/rpm` to `/usr/lib/sysimage/rpm` (with a compatibility symlink in `/var/lib/rpm`). Alpine's `apk` stores its database in `/lib/apk/db/installed`, which similarly travels with the root filesystem rather than `/var`.

> [!TIP]
> When designing your own distribution, placing the package database under `/usr/lib/sysimage/` or `/lib/` makes future transitions to read-only `/usr` snapshots, A/B root partitions, or `bootc` container-native updates significantly cleaner.

## Inspecting Layouts Live with Containers

You can compare all four layouts side by side on any Linux host with `podman` or `docker` without installing VMs:

```bash
for img in debian:12 archlinux:latest alpine:latest fedora:42; do
  echo "=== $img ==="
  podman run --rm "$img" sh -c '
    for p in /bin /sbin /lib /lib64 /usr/sbin; do
      [ -e "$p" ] && printf "  %-10s -> %s\n" "$p" "$(readlink -f "$p")"
    done
    ldd_bin=$(command -v ldd || true)
    [ -n "$ldd_bin" ] && echo "  ldd: $ldd_bin"
  '
done
```

## Layout Migration and Packaging Pitfalls

- **Hardcoded paths in upstream Makefiles**: Makefiles that install to `/lib/udev/rules.d` or `/sbin/mount.foo` fail `pacman` or Fedora RPM packaging checks if they collide with `/lib -> /usr/lib` or `/sbin -> /usr/bin` symlinks during package extraction. Always pass `--prefix=/usr` and `--sbindir=/usr/bin` (or `udevdir=/usr/lib/udev`) when building for `/usr`-merged targets.
- **Cross-distro binary assumptions**: Building a binary on Arch or Fedora (`PT_INTERP` = `/lib64/ld-linux-x86-64.so.2`) and copying it into an Alpine container fails with `not found`. Either compile statically (`-static` with musl) or build inside the target distribution's sysroot.
- **Unmerged `/var` vs `/usr` state**: Storing package metadata in `/var/lib` breaks stateless or factory-reset workflows (`systemd` `ConditionFirstBoot` / empty `/var`) because wiping `/var` erases the record of what is installed in `/usr`.
