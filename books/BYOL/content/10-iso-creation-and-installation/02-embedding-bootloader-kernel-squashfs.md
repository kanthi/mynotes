---
title: Embedding the Bootloader, Kernel, and SquashFS Filesystem
---

# Embedding the Bootloader, Kernel, and SquashFS Filesystem

ISO 9660 is a read-only filesystem without full Linux runtime semantics (`overlay` writes, mutable `/etc`, `/var/log`, or fast random-access compressed block reads). To boot a complete Linux environment or graphical installer from an ISO, distributions embed three distinct payloads inside the `xorriso` staging directory: a bootloader (`GRUB2` or `systemd-boot` + EFI image), the kernel and `initramfs`, and a compressed **SquashFS** root filesystem image layered beneath an in-memory **OverlayFS** writable top layer.

![Hybrid ISO and SquashFS plus OverlayFS live system stack](../../images/diagram-hybrid-iso-squashfs.svg)

## Staging Directory Layout

A clean `iso_root/` staging tree separates firmware boot assets from the compressed OS image:

```text
iso_root/
├── boot/
│   ├── efi.img                  # FAT32 EFI System Partition image (mounted by UEFI)
│   ├── vmlinuz                  # Linux kernel image
│   ├── initramfs.img            # Live-boot initramfs (squashfs + overlayfs + loop)
│   └── grub/
│       ├── grub.cfg             # Boot menu configuration
│       └── i386-pc/
│           └── eltorito.img     # BIOS El Torito core.img
└── LiveOS/
    └── squashfs.img             # Read-only compressed target rootfs
```

## Building the SquashFS Root Filesystem

SquashFS packs an entire root filesystem (`rootfs/`) into a single read-only image with block-level compression, preserving POSIX permissions, extended attributes (`xattrs` for SELinux/capabilities), and hard links.

### Compression Algorithm Trade-offs

| Algorithm | Flag | Decompression Speed | Image Size | Best Use Case |
| :--- | :--- | :--- | :--- | :--- |
| **`zstd`** | `-comp zstd -Xcompression-level 19` | Very fast (~1.5 GB/s/core) | Small (near `xz`) | 2025–2026 default for live & installer ISOs |
| **`xz`** | `-comp xz -Xbcj x86` | Slow (~100–200 MB/s) | Smallest | Bandwidth-constrained minimal netinst ISOs |
| **`lz4`** | `-comp lz4 -Xhc` | Extremely fast (~3+ GB/s) | Largest | Rapid CI/ephemeral appliances & PXE live boots |

Before running `mksquashfs`, strip transient runtime directories and package manager caches from `rootfs/` so they do not bloat the ISO:

```bash
#!/usr/bin/env bash
set -euo pipefail

ROOTFS="./rootfs"
OUT_SQFS="./iso_root/LiveOS/squashfs.img"

mkdir -p "$(dirname "${OUT_SQFS}")"

mksquashfs "${ROOTFS}" "${OUT_SQFS}" \
  -comp zstd \
  -Xcompression-level 19 \
  -b 1M \
  -noappend \
  -all-time "${SOURCE_DATE_EPOCH:-$(date +%s)}" \
  -mkfs-time "${SOURCE_DATE_EPOCH:-$(date +%s)}" \
  -wildcards \
  -e "proc/*" "sys/*" "dev/*" "run/*" "tmp/*" "var/cache/*" "var/tmp/*"
```

> [!NOTE]
> `-b 1M` (1 MiB block size) significantly improves compression ratios on binaries and shared libraries compared to the 128 KiB default, with minimal memory overhead during sequential reads. Ensure your kernel enables `CONFIG_SQUASHFS=y`, `CONFIG_SQUASHFS_ZSTD=y`, and `CONFIG_SQUASHFS_XATTR=y`.

## Constructing the FAT32 EFI System Partition (`efi.img`)

UEFI firmware cannot read ISO 9660 or SquashFS natively; it requires a FAT12/16/32 filesystem containing `\EFI\BOOT\BOOTX64.EFI` (or `BOOTAA64.EFI` on AArch64). Using `mtools` (`mformat` and `mcopy`) builds `efi.img` completely in userspace without `losetup` or `root` privileges—essential for unprivileged CI pipelines:

```bash
#!/usr/bin/env bash
set -euo pipefail

EFI_IMG="./iso_root/boot/efi.img"

# 1. Allocate a 64 MiB image (large enough to guarantee valid FAT32 cluster counts)
truncate -s 64M "${EFI_IMG}"
mkfs.fat -F 32 -n "EFI_BOOT" "${EFI_IMG}"

# 2. Build a standalone UEFI GRUB binary with all required modules embedded
grub-mkstandalone \
  --format=x86_64-efi \
  --output=/tmp/BOOTX64.EFI \
  --locales="" \
  --fonts="" \
  "boot/grub/grub.cfg=./iso_root/boot/grub/grub.cfg"

# 3. Populate the FAT32 image without loop-mounting
mmd -i "${EFI_IMG}" ::/EFI ::/EFI/BOOT
mcopy -i "${EFI_IMG}" /tmp/BOOTX64.EFI ::/EFI/BOOT/BOOTX64.EFI
```

For BIOS boot, build `eltorito.img` by prepending GRUB's `cdboot.img` to a `core.img` containing `biosdisk`, `iso9660`, `search`, and `normal`:

```bash
grub-mkimage \
  --format=i386-pc \
  --prefix="/boot/grub" \
  --output=/tmp/core.img \
  biosdisk iso9660 search search_label normal linux echo

cat /usr/lib/grub/i386-pc/cdboot.img /tmp/core.img > ./iso_root/boot/grub/i386-pc/eltorito.img
```

> [!WARNING]
> Do not shrink `efi.img` below ~36 MiB when formatting with `mkfs.fat -F 32`. FAT32 requires at least 65,525 clusters; smaller images cause `mkfs.fat` to fail or fall back to FAT16/FAT12, which some strict UEFI firmware implementations reject when booting from USB GPT partitions.

## Bootloader Configuration (`grub.cfg`)

The bootloader locates the ISO by its volume label (`search --no-floppy --set=root --label DISTRO_2026_04`), loads `vmlinuz` and `initramfs.img`, and passes the label to the `initramfs` live-boot hook:

```text
set timeout=5
set default=0

search --no-floppy --set=root --label DISTRO_2026_04

menuentry "Boot Live System" {
    linux /boot/vmlinuz root=live:LABEL=DISTRO_2026_04 rd.live.image quiet
    initrd /boot/initramfs.img
}

menuentry "Boot Live System (Copy to RAM)" {
    linux /boot/vmlinuz root=live:LABEL=DISTRO_2026_04 rd.live.image rd.live.ram quiet
    initrd /boot/initramfs.img
}
```

## The `initramfs` Live-Boot Pivot: SquashFS + OverlayFS

During early boot, the kernel unpacks `initramfs.img` into `initramfs` (`tmpfs`), executes `/init`, and assembles the writable root filesystem before calling `switch_root`. See [Creating a Custom initramfs](../04-boot-process-and-bootloaders/04-creating-custom-initramfs.md) for the base `initramfs` structure.

The live-boot sequence executes five deterministic steps:

1. **Locate the ISO block device**: Wait for `udev` or poll `/dev/disk/by-label/DISTRO_2026_04` (or `blkid -L DISTRO_2026_04`) so slow USB 2.0/3.0 controllers have time to enumerate.
2. **Mount the ISO read-only**: `mount -t iso9660 -o ro "$ISO_DEV" /run/initramfs/live`.
3. **Optional `toram` copy**: If `rd.live.ram` is on `/proc/cmdline`, copy `squashfs.img` into a `tmpfs` mount (`/run/initramfs/toram/squashfs.img`) and unmount the physical ISO device so the user can remove the USB drive.
4. **Mount SquashFS and assemble OverlayFS**:

```bash
#!/bin/sh
# Snippet inside initramfs /init after ISO_DEV is mounted at /run/initramfs/live
mkdir -p /run/rootfsbase /run/overlay /run/newroot

# Mount the compressed read-only lower layer
mount -t squashfs -o loop,ro /run/initramfs/live/LiveOS/squashfs.img /run/rootfsbase

# Back upperdir and workdir with a single tmpfs (required by OverlayFS)
mount -t tmpfs -o size=50%,mode=0755 tmpfs /run/overlay
mkdir -p /run/overlay/upper /run/overlay/work

# Merge read-only SquashFS + writable tmpfs into /run/newroot
mount -t overlay overlay \
  -o lowerdir=/run/rootfsbase,upperdir=/run/overlay/upper,workdir=/run/overlay/work \
  /run/newroot

# Hand off PID 1 to the real init inside the merged root
exec switch_root /run/newroot /sbin/init
```

5. **Pivot (`switch_root`)**: `switch_root` deletes the temporary `initramfs` contents, `chroot`s into `/run/newroot`, and `exec`s `/sbin/init` (such as `systemd`), which mounts `/etc`, `/usr`, and `/var` seamlessly over the merged OverlayFS.

## Production Failure Modes

- **`overlayfs: workdir and upperdir must reside under the same mount`**: Creating `/run/overlay/upper` and `/run/overlay/work` on separate `tmpfs` mounts fails with `EINVAL`. Always mount a single `tmpfs` at `/run/overlay` and create both `upper` and `work` as subdirectories inside it.
- **`mount: unknown filesystem type 'squashfs'` or `'overlay'` in `initramfs`**: The kernel was compiled with `CONFIG_SQUASHFS=m` or `CONFIG_OVERLAY_FS=m`, but the `initramfs` generator omitted `squashfs.ko`, `zstd_decompress.ko`, `loop.ko`, or `overlay.ko` from `/lib/modules` inside `initramfs.img`. Either compile them built-in (`=y`) or explicitly include them in `dracut`/`mkinitcpio` module lists.
- **USB drive enumeration race (`unable to find root device`)**: Slow USB flash controllers take 2–5 seconds to register after kernel PCI/XHCI probe. Running `blkid` once immediately in `/init` fails; loop with `udevadm settle` or a bounded retry loop with `sleep 0.25`.
- **Out-of-memory panic in `rd.live.ram` or heavy OverlayFS writes**: Because `upperdir` lives in `tmpfs`, writing large package updates or Docker images inside a live session consumes physical RAM. Keep default `tmpfs` `size=50%` and document RAM minimums when enabling `rd.live.ram`; see [Live vs. Minimal ISO Strategies](06-live-vs-minimal-iso-strategies.md) and [Troubleshooting: ISO and Installation Issues](07-troubleshooting-iso-installation-issues.md).
