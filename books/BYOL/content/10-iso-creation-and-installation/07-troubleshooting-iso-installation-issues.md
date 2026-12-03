---
title: 'Troubleshooting: ISO and Installation Issues'
---

# Troubleshooting: ISO and Installation Issues

ISO boot and installation failures occur across four distinct boundaries: **firmware/bootloader handoff**, **early `initramfs` (`dracut`) root discovery**, **installer storage/payload execution**, and **first-boot target transition**. Because each stage discards or replaces the previous environment, diagnosing failures requires capturing logs at the exact boundary where execution stalls.

## Fast Triage with QEMU/KVM Before Bare Metal

Testing an ISO on physical hardware wastes minutes per reboot cycle. Always reproduce boot and installer failures locally with `qemu-system-x86_64` and OVMF (UEFI firmware) using serial console output so you can capture every kernel and `dracut` line:

```bash
# Create a disposable 20G qcow2 target disk
qemu-img create -f qcow2 /tmp/test-disk.qcow2 20G

# Boot the ISO under UEFI (OVMF) with KVM acceleration and serial console
qemu-system-x86_64 \
  -enable-kvm -m 4096 -smp 4 -cpu host \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/edk2/x64/OVMF_CODE.4m.fd \
  -drive file=/tmp/test-disk.qcow2,if=virtio,format=qcow2 \
  -cdrom ./custom-installer.iso \
  -boot d \
  -nographic \
  -serial mon:stdio
```

To force kernel output to the serial console in QEMU, press `e` at the GRUB menu and append `console=ttyS0,115200n8` to the `linux` line.

> [!TIP]
> Test **both** UEFI (`-drive if=pflash,...OVMF_CODE...`) and Legacy BIOS (omit the OVMF `pflash` argument) in QEMU. A hybrid ISO created with `xorriso` can boot cleanly in BIOS via `isolinux` while failing silently in UEFI due to a malformed `efiboot.img` FAT partition.

## Stage 1: Firmware & Bootloader Failures

| Symptom | Root Cause | Verification & Fix |
| :--- | :--- | :--- |
| Firmware skips ISO / drops to UEFI Shell | Missing or non-FAT `efiboot.img` El Torito entry, or wrong GPT/MBR hybrid flags | Inspect ISO layout with `xorriso -indev image.iso -report_el_torito plain` |
| `Secure Boot Violation` before GRUB | Unsigned `grubx64.efi` or `vmlinuz` when Secure Boot is enabled | Chainload signed `shimx64.efi` -> `grubx64.efi`, or disable Secure Boot for unsigned dev builds |
| GRUB drops to `grub>` prompt | `grub.cfg` path mismatch inside `memdisk` or wrong `-V` volume label search | Check `search --no-floppy --set=root -l '<VOLID>'` matches `isoinfo -d -i image.iso` |
| `isolinux: Image checksum error` | `isohybrid` / `xorriso` modified boot image without `-boot-info-table` | Rebuild ISO with `-boot-info-table` and `-boot-load-size 4` (see [Bootable ISOs with xorriso](01-bootable-isos-with-xorriso.md)) |

### Inspecting El Torito and Partition Tables

Run `xorriso` and `fdisk` against the built ISO to verify that both BIOS and UEFI boot records exist and point to valid offsets:

```bash
# Verify El Torito boot catalog (BIOS + EFI entries)
xorriso -indev ./custom-installer.iso -report_el_torito plain -report_system_area plain

# Verify Volume ID (must match root=live:CDLABEL= or inst.stage2=hd:LABEL=)
isoinfo -d -i ./custom-installer.iso | grep -E "Volume id|Application id"
```

## Stage 2: Early Initramfs (`dracut`) Failures

If the kernel loads and prints boot messages, then hangs for 60–180 seconds before dropping to `dracut:/#` with:
`Warning: /dev/disk/by-label/<LABEL> does not exist`
or
`dracut-initqueue: timeout - starting timeout scripts`

The kernel booted, but `initramfs` could not locate the SquashFS (`install.img` or `filesystem.squashfs`).

### Diagnosing Inside the `dracut` Emergency Shell

At the `dracut:/#` prompt, inspect what block devices and labels the kernel actually sees:

```bash
# List detected block devices, filesystems, and exact LABELs
blkid

# Check if the ISO / USB device node exists and is readable
ls -la /dev/disk/by-label/

# Inspect the exact dracut failure log
journalctl -xb --no-pager | grep -iE "dracut|squash|loop|mount|error"

# View the active kernel command line
cat /proc/cmdline
```

Common root causes in Stage 2:
1. **Volume Label Truncation**: ISO 9660 Volume IDs are limited to 32 characters. If `xorriso -V` was truncated or contains spaces that were not escaped (`\x20` in `udev` `/dev/disk/by-label/`), `CDLABEL=` will never match. Keep ISO volume labels short, uppercase/alphanumeric with hyphens (e.g., `MYDISTRO-2026-X86_64`).
2. **Missing Storage / USB / Virtio Drivers**: A custom `initramfs` built with `dracut --hostonly` on a build server will omit `nvme`, `virtio_blk`, `ahci`, or `usb_storage` drivers needed on target hardware. Always build ISO `initramfs` images with `--no-hostonly` and include `dmsquash-live` and `livenet` modules.
3. **Corrupted ISO Write on USB (`dd` vs. Ventoy/Rufus)**: Writing a hybrid ISO in Windows "ISO mode" instead of "DD mode" rewrites the filesystem label or strips hidden boot partitions. Verify the USB stick's integrity with `checkisomd5 /dev/sdX` (if `implantisomd5` was run during build).

> [!WARNING]
> Never build an installer `initramfs` with `dracut --hostonly` enabled. A host-only `initramfs` strips out drivers for storage controllers not present on the build host, causing `dracut-initqueue` timeouts on any different hardware model or VM hypervisor.

## Stage 3: Installer Execution Failures

Once `stage2` mounts and the installer (Anaconda, Calamares, or Subiquity) starts, failures typically stem from **disk locking**, **repository metadata**, or **chroot execution**.

### Storage & Partitioning Errors

- **`Device is busy` / `blivet` or `KPMCore` cannot wipe disk**: A previous Linux install left active LVM Volume Groups, `mdraid` arrays, or `dm-crypt` mappings that `udev` auto-activated during boot. Clear them before retrying:

```bash
# Deactivate all LVM volume groups and RAID arrays on the target host
vgchange -an
mdadm --stop --scan
wipefs -af /dev/nvme0n1
```

- **GPT Backup Header Corruption**: Re-imaging a smaller disk from an image or failing to run `zerombr` / `clearpart --all --initlabel` leaves stale GPT backup headers at the end of the disk, causing `parted` to abort. Run `sgdisk --zap-all /dev/nvme0n1` in `%pre` or a live terminal.

### Extracting Installer Logs Without Networking

When an installer crashes inside a headless VM or bare-metal console, switch to a virtual terminal (`Ctrl+Alt+F2` in Anaconda/Calamares) and inspect or copy the logs:

```bash
# Anaconda log locations (during install)
ls -lh /tmp/anaconda.log /tmp/storage.log /tmp/packaging.log /tmp/syslog

# Calamares log location
cat /root/.cache/calamares/session.log | tail -n 100

# Ubuntu Subiquity / Curtin logs
ls -lh /var/log/installer/subiquity-server-debug.log /var/log/installer/curtin-install.log
```

## Stage 4: Target System Fails After First Reboot

If the installer reports success and reboots, but the newly installed OS drops to `grub>` or an `initramfs` emergency shell:

1. **Missing `efibootmgr` NVRAM Entry**: Some UEFI firmwares (or QEMU without persistent `OVMF_VARS.fd`) ignore `efibootmgr` writes or wipe NVRAM across reboots. Ensure the bootloader is also installed to the UEFI fallback path `/boot/efi/EFI/BOOT/BOOTX64.EFI` (`grub-install --removable` or `shim` fallback).
2. **`/etc/fstab` UUID Mismatch**: If `mkfs` or `btrfs` subvolume formatting ran *after* `genfstab` / `fstab` generation, `/etc/fstab` references an old UUID. Boot the live ISO, mount `/dev/nvme0n1p2` to `/mnt`, and compare `blkid` output against `/mnt/etc/fstab`.
3. **Target `initramfs` Missing `lvm` / `crypt` Hooks**: If you installed onto LUKS2 or LVM via Calamares or a custom script without running `mkinitcpio -P` / `dracut --regenerate-all --force` inside the chroot, the target kernel cannot unlock its root partition. Chroot in from the live ISO and regenerate:

```bash
# Recover and regenerate target initramfs + GRUB from a Live ISO
mount /dev/nvme0n1p2 /mnt
mount /dev/nvme0n1p1 /mnt/boot/efi
for dir in /dev /dev/pts /proc /sys /sys/firmware/efi/efivars; do
  mount --bind "$dir" "/mnt$dir"
done

chroot /mnt /bin/bash -c "dracut --regenerate-all --force && grub2-mkconfig -o /boot/grub2/grub.cfg"
```

> [!CAUTION]
> Always bind-mount `/sys/firmware/efi/efivars` before running `grub-install` or `bootctl install` inside a recovery chroot. Without `efivars`, UEFI NVRAM updates silently fail or abort with `EFI variables are not supported on this system`.
