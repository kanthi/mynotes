---
title: GRUB, systemd-boot, and Other Bootloaders
---

# GRUB, systemd-boot, and Other Bootloaders

Choosing a bootloader is an architectural decision that trades filesystem flexibility against security surface and maintenance complexity. In 2025–2026, Linux distributions have largely bifurcated into two camps: minimal UEFI-native loaders (`systemd-boot` and Unified Kernel Images) that delegate storage and crypto to the firmware and kernel, and full-featured multi-platform loaders (`GRUB`, `Limine`, `U-Boot`) that ship their own disk, filesystem, and network drivers.

## Bootloader Architecture Comparison

| Bootloader | Firmware Targets | Native Filesystems | BLS Type #1 / #2 (UKI) | Secure Boot & TPM2 | Codebase & Attack Surface |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`systemd-boot`** | UEFI only (`x86_64`, `aarch64`, `riscv64`) | FAT12/16/32 (via UEFI) + `XBOOTLDR` | Full Type #1 & #2 | Native via `shim` + `systemd-stub` PCRs | ~100 KiB PE32+; minimal |
| **`GRUB` (GRUB 2)** | BIOS, UEFI, OpenFirmware, Coreboot | `ext4`, `btrfs`, `xfs`, `f2fs`, `zfs`, `fat`, `iso9660` | Partial (distro patches) | Supported via `shim` + SBAT | Large (~300k+ LoC); many parsers |
| **Direct EFI Stub / UKI** | UEFI only | ESP FAT32 only | Type #2 (self-contained) | Native `systemd-stub` / `ukify` | Zero intermediate bootloader |
| **`Limine`** | BIOS, UEFI | FAT, `ext2/3/4`, `iso9660` | Custom `limine.conf` | Supported (no SBAT ecosystem) | Small, modern C |
| **`rEFInd`** | UEFI only | FAT, `ext4`, `btrfs`, `hfs+` (via EFI drivers) | Auto-scans kernels & UKIs | Supported via `shim` / MOK | Medium; graphical picker |
| **`U-Boot`** | SoC BootROM / TF-A (ARM64, RISC-V) | FAT, `ext4`, `btrfs`, `squashfs` | `extlinux.conf` + UEFI `bootmeth` | Verified Boot (FIT) / UEFI | Medium; board-specific |

## `systemd-boot` and the Boot Loader Specification

`systemd-boot` is a UEFI-only boot manager that intentionally avoids implementing filesystem drivers, RAID/LVM parsers, or complex scripting languages. It relies entirely on UEFI's built-in FAT32 driver to read configuration and kernel images from the ESP (and optionally an `XBOOTLDR` partition).

### Directory Layout on the ESP

`systemd-boot` follows the UAPI Boot Loader Specification (BLS), separating loader configuration from per-kernel drop-in entries:

```text
/efi/
├── EFI/
│   ├── BOOT/
│   │   └── BOOTX64.EFI          # Fallback copy of systemd-bootx64.efi
│   ├── Linux/
│   │   └── byol-6.12.10.efi     # BLS Type #2: Unified Kernel Image (auto-discovered)
│   └── systemd/
│       └── systemd-bootx64.efi
└── loader/
    ├── loader.conf              # Global timeout, default entry, editor toggle
    ├── random-seed              # Entropy seed passed to kernel
    └── entries/
        └── byol-6.12.10.conf    # BLS Type #1: Text drop-in entry
```

### Configuration Examples

Global settings in `/efi/loader/loader.conf`:

```text
default @saved
timeout 3
console-mode max
editor no
```

Setting `editor no` prevents an attacker with physical keyboard access from appending `init=/bin/sh` or `systemd.unit=emergency.target` at the boot menu—an essential hardening step when pairing `systemd-boot` with LUKS2 or Secure Boot.

A BLS Type #1 drop-in entry in `/efi/loader/entries/byol-6.12.10.conf`:

```text
title      BYOL Linux (6.12.10)
version    6.12.10
linux      /vmlinuz-6.12.10
initrd     /intel-ucode.img
initrd     /initramfs-6.12.10.img
options    root=PARTUUID=8a2f4b10-1234-4abc-9def-0123456789ab rw quiet
```

Install or update `systemd-boot` and write the UEFI NVRAM entry with `bootctl`:

```bash
# Install systemd-boot to the ESP mounted at /efi (or /boot) and register NVRAM BootOrder
bootctl --esp-path=/efi install

# Verify installed version, Boot Loader Interface variables, and detected entries
bootctl status
```

## Unified Kernel Images (UKIs) with `ukify`

A Unified Kernel Image (UKI) is a single PE32+ executable that combines `systemd-stub`, the Linux kernel (`vmlinuz`), the `initramfs` (including microcode), the kernel command line, `/etc/os-release`, and an optional boot splash into named PE sections (`.linux`, `.initrd`, `.cmdline`, `.osrel`).

UKIs solve a critical Secure Boot gap: traditional bootloaders verify the kernel binary, but leave the `initramfs` and kernel command line unsigned on disk. Because a UKI wraps all three inside one PE32+ image, a single Authenticode signature covers the entire boot payload, and `systemd-stub` measures each section into TPM2 PCRs before jumping to the kernel.

```bash
# Build a Unified Kernel Image using systemd's ukify tool
ukify build \
  --linux=/boot/vmlinuz-6.12.10 \
  --initrd=/boot/intel-ucode.img \
  --initrd=/boot/initramfs-6.12.10.img \
  --cmdline="root=UUID=11223344-5566-7788-99aa-bbccddeeff00 rw quiet" \
  --os-release=@/etc/os-release \
  --output=/efi/EFI/Linux/byol-6.12.10.efi
```

`systemd-boot` automatically discovers any `.efi` file in `/efi/EFI/Linux/` without needing a `.conf` file in `/loader/entries/`. You can also boot a UKI directly from UEFI firmware via `efibootmgr` with no bootloader at all.

## GRUB (Grand Unified Bootloader)

GRUB remains the standard choice when a distribution must support legacy BIOS, boot from `ext4`/`btrfs`/`zfs` `/boot` partitions, unlock LUKS1/LUKS2-encrypted `/boot` before loading the kernel, or provide rich interactive rescue scripting.

### Modular Architecture

GRUB splits into a minimal core image (`core.img` on BIOS, `grubx64.efi` on UEFI) and hundreds of dynamically loadable modules (`*.mod`) stored in `/boot/grub/x86_64-efi/` (or `i386-pc/`). At boot, GRUB reads `/boot/grub/grub.cfg` to render the menu and load the kernel.

Rather than hand-editing `/boot/grub/grub.cfg`, distributions configure `/etc/default/grub` and regenerate `grub.cfg` via `grub-mkconfig`:

```bash
# /etc/default/grub
GRUB_DEFAULT=saved
GRUB_SAVEDEFAULT=true
GRUB_TIMEOUT=5
GRUB_DISTRIBUTOR="BYOL"
GRUB_CMDLINE_LINUX_DEFAULT="quiet loglevel=3"
GRUB_ENABLE_CRYPTODISK=y
```

```bash
# Install GRUB for UEFI and generate grub.cfg
grub-install --target=x86_64-efi --efi-directory=/boot/efi --bootloader-id=BYOL --recheck
grub-mkconfig -o /boot/grub/grub.cfg
```

> [!CAUTION]
> GRUB's `cryptomount` module supports LUKS2 headers, but only with `PBKDF2` key derivation—not `Argon2id`, which is `cryptsetup`'s default for LUKS2. If you encrypt `/boot` with LUKS2 for GRUB, format it with `cryptsetup luksFormat --type luks2 --pbkdf pbkdf2` (or keep `/boot` unencrypted and use a UKI + TPM2).

## `Limine`, `rEFInd`, and `U-Boot`

- **`Limine`:** A modern, lightweight BIOS + UEFI bootloader with a clean `limine.conf` syntax and built-in `ext2/3/4` and FAT drivers. Well suited for custom distributions and hobbyist OS builds that need both BIOS and UEFI support without GRUB's complexity.
- **`rEFInd`:** A graphical UEFI boot manager that dynamically scans all partitions at boot time for Linux kernels with `CONFIG_EFI_STUB=y`, UKIs, and other OS loaders. Useful for multi-boot workstations, though less common as a default distro bootloader.
- **`U-Boot`:** The dominant firmware/bootloader on ARM64 and RISC-V single-board computers (Raspberry Pi, Rockchip, SiFive). Modern U-Boot (2024+) implements standard UEFI Boot Services (`bootmeth_efi`), allowing ARM64 distributions to ship standard `systemd-boot` or `GRUB` EFI binaries and BLS entries identically to x86_64 servers.

## Common Bootloader Failure Modes

- **`grub rescue>` prompt with `unknown filesystem` or `normal.mod not found`:** GRUB's embedded `prefix` points to the wrong partition UUID or `/boot/grub` was moved without re-running `grub-install`. Verify `$prefix` and `$root` with `set` inside the rescue shell, locate the partition with `ls (hd0,gpt2)/boot/grub`, and reload `insmod normal; normal`.
- **`systemd-boot` shows an empty menu or "Reboot Into Firmware Interface" only:** The kernel and initramfs were placed on an `ext4` `/boot` partition instead of the FAT32 ESP or `XBOOTLDR` partition. `systemd-boot` cannot read `ext4`; move kernels/UKIs onto the ESP or configure an `XBOOTLDR` partition.
- **Secure Boot fails after distro upgrade (`Security Violation` / SBAT error):** Microsoft and Linux vendors periodically push SBAT (Secure Boot Advanced Targeting) revocations into UEFI `dbx` or `shim` to block vulnerable older `grubx64.efi` builds. Ensure `shim`, `grub`, and `systemd-boot` are updated together on the ESP, not just inside `/usr/lib/`.
