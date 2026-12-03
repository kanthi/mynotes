---
title: BIOS, UEFI, and the EFI System Partition
---

# BIOS, UEFI, and the EFI System Partition

Firmware dictates how storage is partitioned, how executables are formatted, and how the operating system proves its integrity before the kernel runs. While legacy BIOS (Basic Input/Output System) shaped x86 booting for four decades, modern 2025–2026 distributions target UEFI (Unified Extensible Firmware Interface) with GPT (GUID Partition Table) as the primary baseline, retaining BIOS support only for legacy hardware and certain virtualized cloud environments.

## Legacy BIOS and the MBR Constraint

Legacy BIOS operates in 16-bit x86 real mode with a 1 MiB addressable memory limit. It has no understanding of filesystems, partitions, or modern storage protocols. Instead, it relies on a fixed-offset chain of raw sector reads:

1. After POST, BIOS reads LBA 0 (the first 512 bytes) of the selected disk into physical address `0x7C00` and jumps to it if bytes `510–511` contain the `0x55AA` boot signature.
2. Those 512 bytes—the Master Boot Record (MBR)—contain only **446 bytes** of executable Stage 1 machine code, followed by a **64-byte** partition table (four 16-byte entries) and the 2-byte signature.
3. Because 446 bytes cannot parse `ext4`, `btrfs`, or `xfs`, Stage 1 code uses BIOS `INT 13h` interrupts to load raw sectors from the gap between LBA 0 and the first partition (typically LBA 1–62, or 31 KiB, before 1 MiB alignment became standard) or from a dedicated partition's Volume Boot Record (VBR).

### Structural Limits of MBR

- **2 TiB Ceiling:** MBR stores partition start LBAs and sector counts as 32-bit unsigned integers. With standard 512-byte sectors, $2^{32} \times 512\text{ B} = 2\text{ TiB}$.
- **Four Primary Partitions:** Exceeding four partitions requires wrapping logical partitions inside an Extended Partition linked list.
- **No Checksums or Security:** There is no CRC integrity check on the partition table and no native mechanism for cryptographic signature verification before executing Stage 1 code.

## UEFI Architecture and Boot Mechanics

UEFI replaces 16-bit real-mode sector scraping with a 32-bit or 64-bit flat-mode execution environment (matching the CPU architecture, e.g., `x64` or `AA64`). Firmware natively understands GPT partitions, FAT filesystems, and PE32+ (Portable Executable) binaries—the same COFF-based binary format used by Windows `.exe` files, without requiring an OS loader to parse them.

### Boot Services vs. Runtime Services

UEFI exposes two function pointer tables via the `EFI_SYSTEM_TABLE` passed to every EFI application:

- **Boot Services (`gBS`):** Active only until the OS calls `ExitBootServices()`. Provides memory allocation, protocol discovery, block I/O, FAT filesystem access, graphics output (GOP), and `LoadImage()`/`StartImage()`.
- **Runtime Services (`gRT`):** Survives `ExitBootServices()` and remains mapped in the Linux kernel's virtual address space. Provides RTC clock access, system reset, and UEFI NVRAM variable read/write (`GetVariable`, `SetVariable`), which `efibootmgr` uses via `/sys/firmware/efi/efivars/`.

### UEFI NVRAM Boot Variables

UEFI stores boot configuration in motherboard NVRAM rather than in raw disk sectors. Each entry (`Boot0000`, `Boot0001`, ...) contains a human-readable label, a UEFI Device Path (pointing to a specific disk GPT `PARTUUID` and `\EFI\...\file.efi`), and optional load arguments. The `BootOrder` variable defines the priority list, while `BootNext` triggers a one-time override on the next reboot.

```bash
# Inspect UEFI NVRAM variables from Linux
ls /sys/firmware/efi/efivars/ | grep -E '^(Boot|SecureBoot|PK|KEK|db)'

# Create a direct UEFI boot entry for a Unified Kernel Image (no intermediate bootloader)
efibootmgr --create \
  --disk /dev/nvme0n1 --part 1 \
  --label "CustomLinux UKI" \
  --loader '\EFI\Linux\custom-6.12.efi'
```

> [!WARNING]
> Always quote backslashes (`'\EFI\Linux\...'`) in shell commands passed to `efibootmgr`. UEFI paths use Windows-style backslashes, and an unquoted backslash is stripped by `bash`, producing an invalid path in NVRAM.

## GPT (GUID Partition Table) Layout

GPT eliminates MBR's 2 TiB limit (using 64-bit LBAs) and protects against corruption by storing both a primary and a backup header with CRC32 checksums:

| LBA Range | Component | Purpose |
| :--- | :--- | :--- |
| `LBA 0` | Protective MBR | Single partition entry of type `0xEE` spanning the disk (up to 2 TiB) so legacy MBR tools see the disk as occupied. |
| `LBA 1` | Primary GPT Header | Disk GUID, usable LBA range, header CRC32, and partition array CRC32. |
| `LBA 2..33` | Partition Entry Array | 128 entries (128 bytes each), each containing a Partition Type GUID, unique `PARTUUID`, start/end LBAs, attributes, and UTF-16 name. |
| `LBA -33..-2` | Backup Partition Array | Redundant copy of the 128 partition entries at the end of the disk. |
| `LBA -1` | Backup GPT Header | Redundant header used for recovery if LBA 1 is damaged. |

### Essential Partition Type GUIDs

Modern tools (`systemd-gpt-auto-generator`, `systemd-repart`, `bootctl`) automatically discover partitions by their standardized GPT Partition Type GUIDs—defined in the UAPI Group's Discoverable Partitions Specification (DPS)—reducing or eliminating `/etc/fstab` boilerplate:

| Role | GPT Type GUID | `sgdisk` Code |
| :--- | :--- | :--- |
| EFI System Partition (ESP) | `c12a7328-f81f-11d2-ba4b-00a0c93ec93b` | `ef00` |
| Extended Boot Loader (`XBOOTLDR`) | `bc13c2ff-59e6-4262-a352-b275fd6f7172` | `ea00` |
| BIOS Boot Partition (for GRUB on GPT) | `21686148-6449-6e6f-744e-656564454649` | `ef02` |
| Linux Root (`x86-64`) | `4f68bce3-e8cd-4db1-96e7-fbcaf984b709` | `8304` |
| Linux Root (`aarch64`) | `b921b045-1df0-41c3-af44-4c6f280d33e2` | `8305` |

## The EFI System Partition (ESP) and XBOOTLDR

Every UEFI-bootable disk requires an EFI System Partition (ESP) marked with the ESP Type GUID (`c12a7328-...`) and formatted as **FAT32** (`vfat`). Although the UEFI specification technically permits FAT12 and FAT16 for removable media, desktop and server firmware implementations overwhelmingly expect FAT32 for fixed drives and silently ignore exFAT, ext4, or Btrfs ESPs.

### Sizing and Layout in 2025–2026

Historically, distributions created 100–260 MiB ESPs because they only held a 1 MiB GRUB binary. In 2025–2026, Unified Kernel Images (UKIs)—each embedding a kernel, initramfs, microcode, and splash/cmdline—range from 40 MiB to 120 MiB per kernel version. Keeping three kernel generations plus firmware capsule updates (`fwupd`) requires **at least 1 GiB (1024 MiB)** for the ESP.

When dual-booting with another OS that created a cramped 100 MiB ESP, create a second **1–2 GiB `XBOOTLDR` partition** (`ea00`, FAT32 or ext4 if supported by the bootloader) rather than resizing the existing ESP. Bootloaders conforming to the Boot Loader Specification (`systemd-boot`, patched `GRUB`) automatically scan `XBOOTLDR` for kernels and UKIs while leaving the original ESP untouched.

### Mount Point Conventions

Distributions mount the ESP at one of three locations:

- **`/efi`:** Recommended by the UAPI Boot Loader Specification when using an `XBOOTLDR` partition at `/boot`. Keeps raw EFI binaries cleanly separated from kernels.
- **`/boot`:** Common on `systemd-boot` single-partition setups where the ESP holds both `\EFI\systemd\systemd-bootx64.efi` and `\EFI\Linux\*.efi` UKIs. Note that FAT32 lacks POSIX permissions and symlinks, so package managers must not attempt `chmod` or symlink creation inside `/boot` if `/boot` is FAT32.
- **`/boot/efi`:** Traditional GRUB convention where `/boot` is `ext4` (or part of `/`) and only the EFI binary resides on the FAT32 ESP mounted at `/boot/efi`.

### The Fallback Boot Path

If NVRAM `BootOrder` entries are cleared (common after a BIOS/UEFI firmware update, CMOS battery reset, or moving a disk to a new motherboard), firmware searches the ESP for the removable-media fallback path:

- `x86_64`: `\EFI\BOOT\BOOTX64.EFI`
- `aarch64`: `\EFI\BOOT\BOOTAA64.EFI`
- `riscv64`: `\EFI\BOOT\BOOTRISCV64.EFI`

When building a custom distribution image or installer, always install a copy of your bootloader (or `shimx64.efi` + `grubx64.efi` / `systemd-bootx64.efi`) to the fallback path so disk images boot out of the box without pre-populated NVRAM.

## Creating and Formatting a GPT + ESP Disk

The following runnable example partitions a loopback disk image (or target block device) with a 1 GiB FAT32 ESP and a Linux `x86-64` root partition using `sgdisk` and `mkfs.fat`:

```bash
#!/usr/bin/env bash
set -euo pipefail

IMG="/tmp/byol-disk.img"
truncate -s 4G "$IMG"

# Wipe existing headers and create a 1 GiB ESP + remaining Linux x86-64 root
sgdisk --zap-all "$IMG"
sgdisk -n 1:2048:+1G -t 1:ef00 -c 1:"EFI System Partition" "$IMG"
sgdisk -n 2:0:0     -t 2:8304 -c 2:"Linux Root" "$IMG"

# Verify GPT structure and Partition Type GUIDs
sgdisk -p "$IMG"

# Attach loop device with partition scanning (-P) to format partitions
LOOP=$(losetup --find --show -P "$IMG")
trap 'losetup -d "$LOOP"' EXIT

mkfs.fat -F 32 -n "EFI" "${LOOP}p1"
mkfs.ext4 -L "root" "${LOOP}p2"

lsblk -o NAME,SIZE,FSTYPE,PARTTYPE,PARTLABEL "$LOOP"
```

## Hybrid BIOS/UEFI Disks

If a custom distribution must boot on both legacy BIOS VMs (like default SeaBIOS QEMU) and UEFI systems from the same GPT disk, add a **1 MiB BIOS Boot Partition** (`21686148-6449-6e6f-744e-656564454649`, `sgdisk` code `ef02`, unformatted) at sectors `34–2047` or `2048–4095`. GRUB's `grub-install --target=i386-pc` embeds `core.img` into this raw partition because GPT's Partition Entry Array occupies sectors `2–33` where MBR Stage 1.5 used to live.

## Common ESP and Firmware Failure Modes

- **Formatting the ESP as FAT16 or exFAT:** Small partitions (< 512 MiB) cause `mkfs.fat` without `-F 32` to default to FAT16, which some UEFI implementations refuse to mount. Always pass `-F 32` explicitly.
- **Wrong `umask` / `fmask` in `/etc/fstab`:** Mounting the ESP with default permissions (`0022`) leaves EFI binaries and random seed files (`/loader/random-seed`) world-readable. Mount the ESP with `fmask=0077,dmask=0077` (or `0177`/`0077`) so only `root` can read or modify boot artifacts.
- **Stale NVRAM entries after cloning a disk:** Cloning a disk with `dd` preserves the ESP `PARTUUID`, but cloning via `tar` or `rsync` onto a newly partitioned disk changes `PARTUUID`. Firmware continues pointing `Boot0000` at the old UUID until `efibootmgr` or `bootctl install` updates NVRAM.
