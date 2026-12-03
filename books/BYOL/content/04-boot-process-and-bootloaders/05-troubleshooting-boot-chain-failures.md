---
title: 'Troubleshooting: Boot Chain Failures'
---

# Troubleshooting: Boot Chain Failures

A Linux boot chain is a sequence of strict handoffs: platform firmware initializes hardware and locates a bootloader on the EFI System Partition (ESP), the bootloader loads the kernel and initramfs into memory, the kernel initializes drivers and mounts the initramfs, and the initramfs mounts and pivots to the real root filesystem before executing PID 1. When a system fails to boot, the fastest way to isolate the fault is to identify the last component that emitted output and the first boundary it failed to cross.

## Isolating the Failing Boot Stage

Each stage in the boot chain owns a distinct failure signature and diagnostic interface.

| Stage | Last Observed Output | Typical Root Cause | Primary Recovery Environment |
| :--- | :--- | :--- | :--- |
| UEFI / Firmware | Firmware logo, PXE fallback, or `No bootable device` | Missing NVRAM entry, wrong GPT type GUID, corrupt ESP FAT32 | UEFI Shell or live ISO |
| Bootloader | `grub rescue>`, `systemd-boot` menu missing, `Security Violation` | Broken `prefix`, invalid BLS/UKI entry, Secure Boot signature mismatch | Bootloader shell (`grub>`) or live ISO |
| Kernel Handoff | Blank screen after menu, immediate reboot, `earlycon` freeze | Missing console parameter, wrong `initrd` path, ACPI/hardware fault | Kernel command line edit (`e` in menu) |
| Initramfs | `(initramfs)` or `dracut:/#` emergency shell | Missing NVMe/RAID/LUKS module, wrong `root=UUID=`, corrupt filesystem | Emergency initramfs shell |
| Root Pivot | `VFS: Cannot open root device` or `switch_root: failed` | Missing `/sbin/init`, missing dynamic linker (`ld-linux`), wrong `init=` | Live ISO + `chroot` |

For distribution development and reproducible debugging, test boot chains inside QEMU with OVMF (UEFI firmware) and serial output redirected to the terminal. Serial consoles capture early kernel messages even when framebuffer drivers fail.

```bash
qemu-system-x86_64 \
  -machine q35,accel=kvm \
  -m 2048 \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/edk2/x64/OVMF_CODE.4m.fd \
  -drive if=pflash,format=raw,file=./OVMF_VARS.4m.fd \
  -drive format=raw,file=./disk.img \
  -nographic \
  -serial mon:stdio
```

When editing the kernel command line inside GRUB or `systemd-boot` to capture early failures, append `console=ttyS0,115200 earlyprintk=serial,ttyS0,115200 ignore_loglevel` so the kernel flushes every ring-buffer message synchronously to the serial port before userspace starts.

## UEFI Firmware, Secure Boot, and ESP Failures

Firmware-stage failures happen before any Linux kernel code executes. They stem from partition metadata errors, missing fallback binaries, or cryptographic policy rejections. For the underlying specification details, see [UEFI and ESP](02-bios-uefi-and-esp.md).

### Missing or Corrupt NVRAM Boot Entries

UEFI stores boot order and target paths in motherboard NVRAM variables (`Boot0001`, `BootOrder`). Firmware updates, disk replacements, or cloning a disk image to a new host often wipe these NVRAM variables.

Inspect and repair NVRAM entries from a live environment booted in UEFI mode:

```bash
# Verify the live environment itself booted via UEFI
ls /sys/firmware/efi/efivars

# List current NVRAM boot entries and boot order
efibootmgr -v

# Recreate a missing entry pointing to systemd-boot or GRUB on disk /dev/nvme0n1, partition 1
efibootmgr --create \
  --disk /dev/nvme0n1 \
  --part 1 \
  --label "CustomLinux" \
  --loader '\EFI\systemd\systemd-bootx64.efi'
```

> [!TIP]
> Always install a fallback bootloader at `\EFI\BOOT\BOOTX64.EFI` on x86_64 (or `\EFI\BOOT\BOOTAA64.EFI` on ARM64). When NVRAM variables are absent or reset, UEFI firmware automatically falls back to this path. With GRUB, pass `--removable` to `grub-install`; with `systemd-boot`, `bootctl install` populates the fallback path automatically.

### Secure Boot Policy and Signature Rejections

With Secure Boot enabled, UEFI firmware refuses to execute any EFI binary whose Authenticode signature does not chain to a certificate in the `db` (Allowed Signatures) database, or whose hash appears in `dbx` (Forbidden Signatures). When using `shim`, the firmware verifies `shimx64.efi`, which then verifies `grubx64.efi` or `systemd-bootx64.efi` against either the distro vendor key or Machine Owner Keys (MOK).

Check Secure Boot state, inspect signatures on Unified Kernel Images (UKIs) or bootloaders, and verify MOK enrollment:

```bash
# Check whether Secure Boot is enforced
mokutil --sb-state

# Verify the PE/COFF signature on a Unified Kernel Image or bootloader
sbverify --list /boot/efi/EFI/Linux/custom-6.12.efi

# Inspect enrolled Machine Owner Keys
mokutil --list-enrolled
```

If a system boots to a `Verification failed: (0x1A) Security Violation` screen after a kernel or bootloader update, one of three conditions occurred:

1. **Unsigned binary**: The updated kernel, UKI, or bootloader was installed without running `sbsign` or `ukify`.
2. **Revoked shim (`dbx` update)**: A firmware or `fwupd` update pushed a new `dbx` revocation list that blacklists an older `shim` binary. Update `shim` and re-sign downstream binaries.
3. **TPM2 PCR 7 mismatch**: Full-disk encryption sealed to TPM2 PCR 7 (Secure Boot policy state) fails to unseal automatically when a new signing key is introduced, dropping the user to a passphrase prompt. Re-enroll the LUKS2 TPM2 token with `systemd-cryptenroll --wipe-slot=tpm2 --tpm2-device=auto /dev/nvme0n1p2`.

### ESP Filesystem and Partition Type Mismatches

UEFI firmware requires the ESP to use a FAT filesystem (FAT32 for disks larger than 512 MiB) and carry the GPT partition type GUID `C12A7328-F81F-11D2-BA4B-00A0C93EC93B`. If `mkfs.ext4` was run on the ESP by mistake, or if the partition type is `Linux filesystem` (`0FC63DAF-8483-4772-8E79-3D69D8477DE4`), firmware silently skips the disk.

```bash
# Check GPT partition type GUID and filesystem type
lsblk -o NAME,PARTTYPE,FSTYPE,MOUNTPOINT /dev/nvme0n1

# Repair FAT32 corruption on an unmounted ESP
umount /boot/efi
fsck.vfat -a /dev/nvme0n1p1
```

## Bootloader Configuration and Kernel Handoff Failures

Once firmware hands off execution to GRUB or `systemd-boot`, failures typically involve broken filesystem references, malformed Boot Loader Specification (BLS) entries, or invalid kernel parameters. See [bootloaders](03-grub-systemd-boot-and-bootloaders.md) for configuration layouts.

### GRUB Rescue and Prefix Mismatches

When GRUB cannot locate its modules directory (`/boot/grub/x86_64-efi` or `/boot/grub/i386-pc`), it drops to `grub rescue>` with an error such as `symbol 'grub_disk_native_sectors' not found` or `file '/boot/grub/x86_64-efi/normal.mod' not found`. This happens when `/boot` moves to a different partition or when `grub-install` wrote an embedded core image pointing to an outdated UUID.

Boot manually from `grub rescue>` by locating the partition containing `/boot/grub`:

```text
grub rescue> ls
(hd0) (hd0,gpt1) (hd0,gpt2) (hd1,gpt1)
grub rescue> ls (hd0,gpt2)/boot/grub
./ ../ x86_64-efi/ grub.cfg
grub rescue> set prefix=(hd0,gpt2)/boot/grub
grub rescue> set root=(hd0,gpt2)
grub rescue> insmod normal
grub rescue> normal
```

Once inside the booted OS, regenerate both the core image and configuration:

```bash
grub-install --target=x86_64-efi --efi-directory=/boot/efi --bootloader-id=CustomLinux
grub-mkconfig -o /boot/grub/grub.cfg
```

> [!WARNING]
> On systems using separate `/boot` and `/` partitions, GRUB paths inside `grub.cfg` are relative to the `/boot` partition root (`/vmlinuz-linux`), not `/boot/vmlinuz-linux`. Mixing these up produces `error: file '/boot/vmlinuz-linux' not found` at boot.

### systemd-boot and Unified Kernel Image (UKI) Failures

`systemd-boot` reads configuration exclusively from the ESP (and optionally an `XBOOTLDR` partition). It does not contain filesystem drivers for ext4, XFS, or Btrfs—only FAT32. If a kernel or initramfs sits on an ext4 `/boot` partition instead of the ESP or `XBOOTLDR`, `systemd-boot` cannot read it.

For UKI deployments, verify the embedded PE sections (`.linux`, `.initrd`, `.cmdline`, `.osrel`) when a UKI fails to boot or ignores kernel arguments:

```bash
# Inspect UKI sections and embedded command line
ukify inspect /boot/efi/EFI/Linux/custom-6.12.efi

# Alternative using binutils if ukify is unavailable
objdump -h /boot/efi/EFI/Linux/custom-6.12.efi
objdump -s -j .cmdline /boot/efi/EFI/Linux/custom-6.12.efi
```

### Kernel Command Line and Console Blindness

If the bootloader loads the kernel and initramfs cleanly (`Booting a command list`) and the screen freezes immediately with no further output, the kernel either panicked before initializing the framebuffer or is logging to a different console device.

Common kernel command-line defects include:

- **Unstable device names**: Using `root=/dev/sda2` or `root=/dev/nvme0n1p2` fails when controller enumeration order changes across boots. Always use `root=UUID=...` or `root=PARTUUID=...`.
- **Missing root delay**: Slow USB, SAS, or NVMe-oF storage may not finish probing before the initramfs checks for the block device. Add `rootwait` (waits indefinitely) rather than arbitrary `rootdelay=5` sleeps.
- **Wrong initramfs or microcode order**: In non-UKI setups, CPU microcode (`intel-ucode.img` or `amd-ucode.img`) must be listed as the *first* `initrd` line, followed by the main initramfs. Reversing them prevents early microcode loading and can leave hardware errata unpatched.

## Initramfs and Root Mount Failures

When the kernel executes `/init` inside the initramfs, control passes to early userspace. If the initramfs cannot assemble the root block device or hand off execution to the real `/sbin/init`, it drops to an emergency shell. For details on building initramfs images, see [custom initramfs](04-creating-custom-initramfs.md); for kernel-level panics prior to initramfs, see [troubleshooting kernel panics](../02-understanding-the-linux-kernel/04-troubleshooting-kernel-panics.md).

### Missing Storage, NVMe, or Crypto Drivers

An initramfs built with host-only optimization (`dracut --hostonly` or `mkinitcpio` `autodetect` hook) strips kernel modules not loaded on the build host. Moving a disk image from a SATA VM to an NVMe bare-metal server or VirtIO-SCSI hypervisor breaks boot immediately because the block driver is absent from the initramfs.

Inspect the modules actually present inside the initramfs archive:

```bash
# On dracut-based distributions
lsinitrd /boot/initramfs-6.12.0.img | grep -E 'nvme|virtio|dm-crypt|btrfs'

# On generic cpio/zstd initramfs images
mkdir -p /tmp/initrd-inspect && cd /tmp/initrd-inspect
zstd -dc /boot/initramfs.img | cpio -idmv
find lib/modules -name '*.ko*'
```

Inside the initramfs emergency shell, check whether the kernel sees the disk at all:

```bash
# List block devices and filesystems recognized by the kernel
lsblk -f
blkid

# Check loaded kernel modules and PCI storage controllers
lsmod
lspci -nnk | grep -A3 -E 'SATA|NVMe|RAID|SCSI'

# Inspect kernel ring buffer for driver probe errors
dmesg | grep -iE 'nvme|ahci|crypt|ext4|btrfs|error|fail'
```

If `blkid` shows the underlying partition (such as `crypto_LUKS`) but no `/dev/mapper/` device exists, test unlocking manually to expose passphrase, keyfile, or cipher module issues:

```bash
cryptsetup luksOpen /dev/nvme0n1p2 cryptroot
```

### VFS Panic and switch_root Failures

When the kernel boots without an initramfs (or after the initramfs fails to find `root=`), it prints:

```text
VFS: Cannot open root device "PARTUUID=..." or unknown-block(0,0): error -6
Kernel panic - not syncing: VFS: Unable to mount root fs on unknown-block(0,0)
```

Error `-6` (`ENXIO`) means the kernel has no driver for the specified block device, or the `PARTUUID`/`UUID` does not match any probed partition. Note that `root=UUID=...` *requires* an initramfs because the kernel itself does not parse filesystem superblocks to resolve `UUID=`—only userspace `blkid`/udev in the initramfs does. Without an initramfs, the kernel only understands device paths (`/dev/vda2`) or `root=PARTUUID=...`.

If the root filesystem mounts successfully inside the initramfs at `/sysroot` (or `/new_root`), but `switch_root` fails with `switch_root: failed to execute /sbin/init: No such file or directory`, the most deceptive cause is a **missing dynamic linker** rather than a missing `/sbin/init` binary. When `/sbin/init` is dynamically linked, the kernel's ELF loader returns `ENOENT` if the `PT_INTERP` interpreter (for example `/lib64/ld-linux-x86-64.so.2` or `/lib/ld-musl-x86_64.so.1`) is missing or is a broken symlink inside the target rootfs.

Verify both the binary and its ELF interpreter from a live environment:

```bash
# Check the ELF interpreter path required by init
readelf -l /mnt/sysroot/sbin/init | grep 'program interpreter'

# Verify the interpreter and all shared libraries resolve inside the target rootfs
chroot /mnt/sysroot /bin/sh -c 'ls -l /sbin/init /lib64/ld-linux-x86-64.so.2 && ldd /sbin/init'
```

> [!CAUTION]
> Never test `switch_root` by copying `ld-linux` from the host live ISO into `/mnt/sysroot` without matching the target distribution's `libc` version. Mismatched `glibc` and `ld-linux` versions cause immediate `SIGSEGV` crashes in PID 1.

## Automated Boot-Chain Verification

In distribution CI pipelines, boot-chain regressions should fail automatically before an ISO or disk image is published. The following script boots a disk image in QEMU with a strict timeout, captures the serial console, and asserts that the boot chain crossed firmware, bootloader, kernel, initramfs, and root pivot into userspace.

```bash
#!/usr/bin/env bash
set -euo pipefail

DISK_IMG="${1:?Usage: $0 <disk.img>}"
OVMF_CODE="${OVMF_CODE:-/usr/share/edk2/x64/OVMF_CODE.4m.fd}"
LOG_FILE="$(mktemp /tmp/boot-verify.XXXXXX.log)"
trap 'rm -f "$LOG_FILE"' EXIT

timeout 45s qemu-system-x86_64 \
  -machine q35,accel=tcg \
  -m 1024 \
  -drive if=pflash,format=raw,readonly=on,file="$OVMF_CODE" \
  -drive format=raw,file="$DISK_IMG",snapshot=on \
  -nographic \
  -serial file:"$LOG_FILE" \
  -monitor none >/dev/null 2>&1 || true

if grep -qE "login:|Reached target Multi-User System|Welcome to" "$LOG_FILE"; then
  echo "PASS: Boot chain reached userspace."
  exit 0
fi

echo "FAIL: Boot chain stalled before userspace. Last 40 serial lines:" >&2
tail -n 40 "$LOG_FILE" >&2
exit 1
```

Using `snapshot=on` keeps the test image immutable across runs, while `timeout` prevents hung emergency shells from stalling CI runners.
