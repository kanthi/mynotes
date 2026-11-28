---
title: Defining Goals and Choosing Components
---

# Defining Goals and Choosing Components

Welcome to the **Capstone Project**. Across Chapters 1 through 12, we analyzed the theory, architecture, and engineering trade-offs of every Linux subsystem. In this chapter, we synthesize those lessons into a complete, self-contained, bootable operating system built from source: **BYOL Linux 1.0**.

```text
+-----------------------------------------------------------------------+
|                       BYOL Capstone Architecture                      |
|                                                                       |
|  Operating System Name:     BYOL Linux 1.0                            |
|  Target Triplet:            x86_64-byol-linux-musl                    |
|  C Standard Library:        musl-libc 1.2.5 (lean, static-friendly)   |
|  Core Utilities:            BusyBox 1.36.1 + selected GNU tools       |
|  Linux Kernel:              6.10.2 Longterm (bzImage + modules)       |
|  Init & Service Manager:    BusyBox PID 1 + OpenRC / custom rcS       |
|  Early Boot & Storage:      Custom cpio initramfs + SquashFS + tmpfs  |
|  Package Manager:           byol-pkg (JSON manifest + zstd tarballs)  |
|  Bootloaders & Media:       Hybrid BIOS (i386-pc) + UEFI (x86_64-efi) |
|  Verification Harness:      QEMU / KVM serial + smoke-test suite      |
+-----------------------------------------------------------------------+
```

## Architectural Design Principles

To keep the capstone rigorous, inspectable, and reproducible on a standard workstation, every design decision follows three rules:

1. **Fast, Self-Contained Compilation:** Choosing `musl-libc` and BusyBox keeps the bootstrap toolchain and core userland under ~180 MB and lets the full build finish in 30–45 minutes on an 8-core host.
2. **Zero Host Contamination:** The final target rootfs (`$SYSROOT`) contains no binaries linked against the host's `/lib/x86_64-linux-gnu/libc.so.6`. Every ELF executable references `/lib/ld-musl-x86_64.so.1`.
3. **Deterministic, Scriptable Output:** Every step—from cross-compiler bootstrap to `xorriso` ISO mastering—is driven by environment variables and clean directory boundaries so the entire OS can be rebuilt unattended in CI.

## Component Bill of Materials (BOM)

Each layer of BYOL Linux maps directly to a verified upstream source tarball and a dedicated build stage in the chapters that follow:

| Layer | Component | Pinned Version | Target Role | Build Chapter |
| :--- | :--- | :--- | :--- | :--- |
| **Toolchain** | Binutils | `2.42` | Cross-assembler (`as`), linker (`ld`), ELF tools | [13.3](./03-cross-compilation-toolchain-setup.md) |
| **Toolchain** | GCC (+ GMP/MPFR/MPC) | `14.1.0` | Two-pass `x86_64-byol-linux-musl-gcc` compiler | [13.3](./03-cross-compilation-toolchain-setup.md) |
| **C Runtime** | `musl-libc` | `1.2.5` | Target `libc.so` + dynamic linker `/lib/ld-musl-x86_64.so.1` | [13.3](./03-cross-compilation-toolchain-setup.md) |
| **Kernel** | Linux Kernel | `6.10.2` | Monolithic kernel (`vmlinuz`) + `usr/include` headers | [13.4](./04-kernel-and-initramfs-construction.md) |
| **Userland** | BusyBox | `1.36.1` | Core POSIX utilities, `ash` shell, `mdev`, `init` | [13.5](./05-core-packages-into-target-rootfs.md) |
| **Packaging** | `zstd` + `byol-pkg` | `1.5.6` + custom | Compressed `.tar.zst` package archives & SHA256 registry | [13.5](./05-core-packages-into-target-rootfs.md) |
| **Bootloader** | GRUB 2 | `2.12` | Dual El Torito BIOS (`bios.img`) & UEFI (`BOOTX64.EFI`) | [13.6](./06-bootloader-configuration.md) |
| **Media** | `squashfs-tools` + `xorriso` | Host tools | Read-only `rootfs.squashfs` + hybrid bootable ISO | [13.7](./07-iso-creation-and-testing.md) |

## Target Filesystem & Boot Layout

Before compiling a single package, lock down the exact layout of both the live ISO media and the booted runtime filesystem tree:

```text
byol-1.0-x86_64.iso (Hybrid GPT/MBR + El Torito)
├── boot/
│   ├── vmlinuz                     # Compiled Linux 6.10.2 bzImage
│   ├── initramfs.img               # gzip/zstd cpio early userspace
│   └── grub/
│       ├── grub.cfg                # Dual-entry live + rescue menu
│       └── bios.img                # i386-pc El Torito stage
├── EFI/
│   └── boot/
│       └── efiboot.img             # 10 MB FAT16 ESP -> /EFI/BOOT/BOOTX64.EFI
└── byol/
    └── rootfs.squashfs             # Compressed target $SYSROOT
```

At runtime, the custom `initramfs` mounts `rootfs.squashfs` read-only at `/mnt/ro`, mounts a writable `tmpfs` at `/mnt/rw`, combines them with `overlayfs` at `/newroot`, and hands execution off via `switch_root /newroot /sbin/init`.

## Host Prerequisite Verification (`version-check.sh`)

Run this pre-flight check on your build host before starting [Chapter 13.2](./02-setting-up-build-environment.md). Missing `bison`, `texinfo`, or `xorriso` mid-build is the most common cause of stalled toolchain passes:

```bash
#!/usr/bin/env bash
# version-check.sh — Verify host build toolchain and QEMU/KVM readiness
set -euo pipefail

required_cmds=(
  bash gcc g++ ld make bison flex m4 texinfo patch
  tar xz bzip2 gzip python3 mksquashfs xorriso
  grub-mkstandalone qemu-system-x86_64
)

echo "=== Host Tool Check ==="
missing=0
for cmd in "${required_cmds[@]}"; do
  if command -v "$cmd" >/dev/null 2>&1; then
    ver="$("$cmd" --version 2>&1 | head -n 1 || true)"
    printf "  [OK] %-20s %s\n" "$cmd" "$ver"
  else
    printf "  [MISSING] %s\n" "$cmd"
    missing=1
  fi
done

echo "=== Disk & Kernel Virtualization Check ==="
df -h "$HOME" | tail -n 1
if [ -r /dev/kvm ] && [ -w /dev/kvm ]; then
  echo "  [OK] /dev/kvm accessible for hardware-accelerated QEMU tests"
else
  echo "  [WARN] /dev/kvm not accessible; QEMU will fall back to TCG emulation"
fi

[ "$missing" -eq 0 ] || { echo "Install missing host tools before continuing."; exit 1; }
```

## Capstone Acceptance Criteria

Your capstone distribution is complete when all five automated verification gates pass inside QEMU:

| Gate | Test Condition | Expected Result |
| :--- | :--- | :--- |
| **1. Dual Firmware Boot** | Boot ISO in QEMU under SeaBIOS and OVMF (UEFI) | Kernel loads `initramfs.img` and mounts `rootfs.squashfs` |
| **2. Zero Host Leakage** | Run `readelf -l /bin/busybox` inside target | Program interpreter is `/lib/ld-musl-x86_64.so.1` |
| **3. PID 1 & OverlayFS** | Inspect `mount` and `ps` after login | `/` is `overlay` over `squashfs` + `tmpfs`; `init` runs as PID 1 |
| **4. Package Verification** | Run `byol-pkg install` / `byol-pkg verify` | Package installs into writable overlay and passes SHA256 check |
| **5. Clean Serial Shutdown** | Issue `poweroff` inside QEMU serial console | Filesystems sync/unmount cleanly and QEMU exits with status `0` |

> [!TIP]
> Keep a copy of `version-check.sh` and your acceptance test script inside `$BYOL_ROOT/scripts/` so you can re-run the entire validation suite automatically after every kernel or userland change.

Let us begin by establishing the isolated build workspace in [Setting Up the Build Environment](./02-setting-up-build-environment.md).
