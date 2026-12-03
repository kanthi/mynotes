---
title: Creating Bootable ISOs with xorriso
---

# Creating Bootable ISOs with xorriso

A modern Linux distribution ISO must boot identically whether burned to an optical disc or written raw (`dd`) to a USB flash drive, on both legacy BIOS (CSM) and UEFI firmware across x86_64 and AArch64. `xorriso` (GNU xorriso, replacing legacy `mkisofs` and `genisoimage`) constructs this dual-purpose **hybrid ISO** in a single pass by combining ISO 9660, Rock Ridge, El Torito boot catalogs, and an MBR/GPT partition table.

## ISO 9660, Rock Ridge, El Torito, and Hybrid Partitioning

Plain ISO 9660 (ECMA-119) restricts filenames to 8.3 uppercase ASCII and has no concept of POSIX permissions, symbolic links, or bootable firmware images. Production distribution ISOs layer four standards into the same `.iso` file:

```text
Offset (512B LBA)
  0         ┌──────────────────────────────────────────────┐
  │         │ System Area (32 KiB):                        │
  │         │  - Protective/Hybrid MBR (LBA 0, isohdpfx)   │
  │         │  - GPT Header & Partition Entries (if GPT)   │
  64 (32K)  ├──────────────────────────────────────────────┤
  │         │ ISO 9660 Primary Volume Descriptor (PVD)     │
  │         │ + Rock Ridge (POSIX perms, symlinks, names)  │
  │         │ + El Torito Boot Record (points to catalog)  │
  │         ├──────────────────────────────────────────────┤
  │         │ El Torito Boot Catalog:                      │
  │         │  - Entry 1: x86 BIOS (no-emul-boot)          │
  │         │  - Entry 2: UEFI (Platform ID 0xEF -> ESP)   │
  │         ├──────────────────────────────────────────────┤
  │         │ ISO 9660 Data Extent:                        │
  │         │  /boot/grub/, /LiveOS/squashfs.img,          │
  │         │  /boot/efi.img (FAT32 ESP image)             │
  │         ├──────────────────────────────────────────────┤
  │ (Appended)  Partition 2: Raw FAT32 ESP (type 0xEF)     │
  └─────────┴──────────────────────────────────────────────┘
```

- **Rock Ridge (`-R` / `-r`)**: Stores POSIX ownership, permissions, device nodes, symbolic links, and long mixed-case filenames inside ISO 9660 System Use fields. Always use `-R` (or `-r` to normalize ownership to `root:root` and strip setuid bits).
- **El Torito**: An ISO 9660 extension used by optical drives and virtual CD-ROM controllers. It points firmware to one or more boot images (for example, a BIOS stage-2 image and a FAT32 EFI System Partition image).
- **Hybrid System Area (MBR + GPT)**: When written to a USB stick via `dd`, firmware treats the `.iso` as a block disk rather than an optical disc and ignores El Torito. `xorriso` writes a hybrid MBR (using `isohdpfx.bin` for ISOLINUX/Syslinux or GRUB's `boot_hybrid.img`) in the first 512 bytes and exposes the FAT32 ESP image as a real GPT/MBR partition (`0xEF` / `EF00`) so UEFI firmware finds `\EFI\BOOT\BOOTX64.EFI` (`BOOTAA64.EFI` on AArch64) directly. See [BIOS, UEFI, and the EFI System Partition](../04-boot-process-and-bootloaders/02-bios-uefi-and-esp.md).

> [!IMPORTANT]
> Match the ISO volume label (`-V "DISTRO_LIVE"`) to the kernel command-line root locator (`root=live:CDLABEL=DISTRO_LIVE` or `root=LABEL=DISTRO_LIVE`). ISO 9660 volume IDs are limited to 32 uppercase ASCII characters, digits, and underscores.

## Building Dual-Boot (BIOS + UEFI) Hybrid ISOs

The following runnable `xorriso` invocation packages an already-staged `iso_root/` directory (containing `/boot/grub/i386-pc/eltorito.img`, `/boot/efi.img`, kernel, initramfs, and rootfs image) into a dual-boot x86_64 hybrid ISO using GRUB2:

```bash
#!/usr/bin/env bash
set -euo pipefail

ISO_ROOT="./iso_root"
OUT_ISO="./distro-2026.04-x86_64.iso"
VOL_LABEL="DISTRO_2026_04"

# Path to GRUB's hybrid MBR stub (location varies slightly by distro)
GRUB_HYBRID_IMG="/usr/lib/grub/i386-pc/boot_hybrid.img"

xorriso -as mkisofs \
  -o "${OUT_ISO}" \
  -V "${VOL_LABEL}" \
  -iso-level 3 \
  -full-iso9660-filenames \
  -R -J -joliet-long \
  --grub2-mbr "${GRUB_HYBRID_IMG}" \
  -partition_offset 16 \
  --grub2-boot-info \
  -b boot/grub/i386-pc/eltorito.img \
    -no-emul-boot \
    -boot-load-size 4 \
    -boot-info-table \
  -eltorito-alt-boot \
  -e boot/efi.img \
    -no-emul-boot \
    -isohybrid-gpt-basdat \
  -append_partition 2 0xef "${ISO_ROOT}/boot/efi.img" \
  -appended_part_as_gpt \
  -iso_mbr_part_type 0x83 \
  "${ISO_ROOT}"
```

### Key Flags Explained

- **`-iso-level 3`**: Allows files larger than 4 GiB inside the ISO (essential when `squashfs.img` or a bundled container registry exceeds 4 GiB).
- **`--grub2-mbr` + `--grub2-boot-info`**: Installs GRUB2's hybrid MBR at LBA 0 and patches the El Torito boot info table inside `eltorito.img` so BIOS boots work from both CD and USB.
- **`-eltorito-alt-boot -e boot/efi.img -no-emul-boot`**: Registers a second El Torito boot entry for UEFI optical boot pointing to the FAT32 ESP image.
- **`-append_partition 2 0xef ... -appended_part_as_gpt`**: Appends the FAT32 ESP image as GPT partition 2 (EFI System Partition) for USB/block-device UEFI boot.
- **`-partition_offset 16`**: Starts partition 1 at sector 16 (8 KiB, or 64 sectors / 32 KiB) so the ISO 9660 filesystem and partition table coexist cleanly without overlapping the MBR/GPT headers.

## Building Pure-UEFI ISOs (AArch64 and Modern x86_64)

On AArch64 servers and modern UEFI-only x86_64 platforms, legacy BIOS El Torito entries are unnecessary. A pure-UEFI `xorriso` build using `systemd-boot` or a Unified Kernel Image (UKI) inside `efiboot.img` is simpler and avoids BIOS MBR quirks:

```bash
xorriso -as mkisofs \
  -o ./distro-2026.04-aarch64.iso \
  -V "DISTRO_2026_04" \
  -iso-level 3 \
  -R \
  -e EFI/efiboot.img \
    -no-emul-boot \
    -isohybrid-gpt-basdat \
  -append_partition 2 0xef ./iso_root/EFI/efiboot.img \
  -appended_part_as_gpt \
  ./iso_root
```

> [!TIP]
> Avoid `-J` (Joliet) unless Windows compatibility for browsing ISO contents is required. Joliet truncates filenames to 64 UTF-16 characters and adds redundant directory trees; Linux and UEFI firmware rely on Rock Ridge and ISO 9660 Level 3.

## Reproducible ISO Generation

By default, `xorriso` embeds the current wall-clock time into the Primary Volume Descriptor (PVD), file timestamps, and GPT/MBR disk UUIDs, breaking bit-for-bit reproducibility. Pin timestamps and volume UUIDs using `SOURCE_DATE_EPOCH`:

```bash
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(git log -1 --format=%ct)}"
ISO_DATE="$(date -u -d "@${SOURCE_DATE_EPOCH}" +%Y%m%d%H%M%S00)"

xorriso -as mkisofs \
  --modification-date="${ISO_DATE}" \
  -volume_date uuid "${ISO_DATE}" \
  -o ./reproducible.iso \
  -V "DISTRO_REPRO" \
  -iso-level 3 -R \
  ...
```

## Verifying Boot Structures and Testing in QEMU

Always inspect the generated ISO's partition table and El Torito catalog before booting, then test both BIOS and UEFI firmware paths in QEMU/KVM.

```bash
# Inspect El Torito entries and System Area (MBR/GPT) directly with xorriso
xorriso -indev ./distro-2026.04-x86_64.iso -report_el_torito plain -report_system_area plain

# Inspect GPT/MBR partition layout as seen by USB/disk firmware
fdisk -l ./distro-2026.04-x86_64.iso
```

Boot-test both optical (`-cdrom`) and raw USB (`-drive format=raw`) modes under UEFI (OVMF) and BIOS (SeaBIOS):

```bash
# 1. UEFI optical boot
qemu-system-x86_64 -enable-kvm -m 2048 -cpu host \
  -bios /usr/share/edk2/x64/OVMF.4m.fd \
  -cdrom ./distro-2026.04-x86_64.iso

# 2. UEFI USB/block-device boot (exercises GPT partition 2 ESP)
qemu-system-x86_64 -enable-kvm -m 2048 -cpu host \
  -bios /usr/share/edk2/x64/OVMF.4m.fd \
  -drive file=./distro-2026.04-x86_64.iso,format=raw,if=virtio

# 3. Legacy BIOS USB boot (exercises hybrid MBR at LBA 0)
qemu-system-x86_64 -enable-kvm -m 2048 -cpu host \
  -drive file=./distro-2026.04-x86_64.iso,format=raw,if=virtio
```

## Production Failure Modes

- **UEFI optical boot works, but `dd` to USB drops to UEFI Shell**: The ISO has `-e boot/efi.img` (El Torito) but is missing `-append_partition 2 0xef` and `-appended_part_as_gpt`. Without the appended GPT ESP partition, UEFI firmware scanning a USB block device sees no FAT32 EFI System Partition.
- **BIOS boot hangs at `GRUB` or `Booting from CD-ROM...` failure**: Missing `-boot-load-size 4 -boot-info-table` or `--grub2-boot-info` prevents the BIOS boot stub from locating the rest of `eltorito.img` on the disc.
- **Volume label truncation breaks `initramfs` mount**: Passing a 40-character `-V` string causes `xorriso` to truncate it to 32 bytes, mismatching `root=LABEL=...` in `grub.cfg`. Always keep `-V` under 32 characters and verify the actual written ID with `blkid -o value -s LABEL ./distro.iso`.
- **File >4 GiB silently corrupted or rejected**: Omitting `-iso-level 3` caps single-file extents at 4 GiB minus 1 byte under ISO 9660 Level 1/2. For constructing the embedded bootloader, kernel, and SquashFS payload staged inside `iso_root/`, see [Embedding the Bootloader, Kernel, and SquashFS Filesystem](02-embedding-bootloader-kernel-squashfs.md).
