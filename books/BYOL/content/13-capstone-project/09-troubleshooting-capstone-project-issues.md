---
title: 'Troubleshooting: Capstone Project Issues'
---

# Troubleshooting: Capstone Project Issues

Assembling a custom Linux distribution from scratch integrates the cross-toolchain, kernel, initramfs, root filesystem, bootloader, and ISO packaging layers into a single bootable artifact. When a build fails or a newly minted ISO refuses to boot, the symptom often appears several layers downstream from the root cause.

## Systematic Triage Workflow

Isolate failures by testing each layer independently before re-running the full ISO pipeline:

```text
Firmware (UEFI/BIOS) -> Bootloader (GRUB/systemd-boot) -> Kernel -> Initramfs -> switch_root -> PID 1 -> Login/Shell
```

Use QEMU with `-nographic` and `-serial mon:stdio` to capture every byte emitted by firmware, bootloader, kernel, and PID 1 without relying on graphical framebuffer output:

```bash
qemu-system-x86_64 \
  -m 2048 \
  -enable-kvm \
  -bios /usr/share/edk2/x64/OVMF.4m.fd \
  -cdrom dist/kestrel-2026.04-x86_64.iso \
  -nographic \
  -serial mon:stdio
```

> [!TIP]
> Append `console=ttyS0,115200 earlyprintk=serial,ttyS0,115200 rd.debug` to the kernel command line in your test bootloader entry so early kernel and initramfs messages stream directly to your terminal.

## Toolchain and Cross-Compilation Failures

### Host Contamination in Target Binaries

**Symptom**: Binaries built for the target rootfs execute on the build host, or fail inside QEMU/chroot with `No such file or directory` even though the executable exists on disk.

**Root cause**: The binary is dynamically linked against the host's program interpreter (for example `/lib64/ld-linux-x86-64.so.2` or `/tools/lib/ld-linux-x86-64.so.2`) or references host libraries in `/usr/lib`.

**Diagnosis and fix**:

```bash
# Inspect the PT_INTERP header and NEEDED shared libraries using readelf (never host ldd on target binaries)
x86_64-kestrel-linux-gnu-readelf -l /mnt/target/bin/bash | grep interpreter
x86_64-kestrel-linux-gnu-readelf -d /mnt/target/bin/bash | grep NEEDED
```

If `PT_INTERP` points to `/tools/...` or a host path, rebuild the package with the final target compiler and ensure `--sysroot=/mnt/target` (or `-Wl,-rpath` stripped) is passed cleanly without `LD_LIBRARY_PATH` leaking from the host environment.

### Missing Kernel Headers or Incompatible ABI

**Symptom**: User-space packages (such as `iproute2`, `systemd`, or `util-linux`) fail to compile with missing `linux/*.h` definitions or `SYS_*` syscall constants.

**Root cause**: `make headers_install` was skipped, installed to the wrong sysroot subdirectory, or generated from a kernel version older than what glibc/musl expects.

**Fix**: Reinstall sanitized UAPI headers into `${SYSROOT}/usr`:

```bash
make -C src/linux ARCH=x86_64 INSTALL_HDR_PATH="${SYSROOT}/usr" headers_install
```

## Initramfs and Early Boot Failures

### `VFS: Cannot open root device` or `Unable to mount root fs`

**Symptom**: The kernel panics immediately after initializing drivers with `VFS: Cannot open root device "LABEL=KESTREL_LIVE" or unknown-block(0,0)`.

**Root cause**: Either the kernel lacks built-in drivers for the storage controller/filesystem (for example, `CONFIG_ISO9660_FS`, `CONFIG_SQUASHFS`, `CONFIG_BLK_DEV_SR`, `CONFIG_VIRTIO_BLK`, or `CONFIG_NVME_CORE` compiled as modules instead of `=y` when no initramfs loads them), or the initramfs `/init` script failed to locate the live medium.

**Diagnosis**:

```bash
# Check kernel config for essential live-ISO and virtio storage options
grep -E 'CONFIG_(ISO9660_FS|SQUASHFS|OVERLAY_FS|BLK_DEV_LOOP|VIRTIO_BLK|VIRTIO_PCI|DEVTMPFS)=' build/linux/.config
```

Every driver required to read the boot medium must either be compiled built-in (`=y`) or explicitly copied into the initramfs alongside `modprobe` and loaded before mounting root.

### `switch_root: failed to execute /sbin/init`

**Symptom**: The initramfs mounts the root filesystem, then panics with `Kernel panic - not syncing: Attempted to kill init!` or drops into an emergency shell reporting `/sbin/init: No such file or directory`.

**Root cause**:
1. `/sbin/init` inside the target rootfs is missing, not executable, or is a broken symlink (e.g., `/sbin/init -> /lib/systemd/systemd` where `/lib` is not symlinked to `/usr/lib` in a merged-`/usr` layout).
2. The dynamic linker (`/lib64/ld-linux-x86-64.so.2` or `/lib/ld-musl-x86_64.so.1`) is missing from the target rootfs.
3. The initramfs `/init` script lacked `#!/bin/sh` or executable permissions (`chmod 0755 init`).

**Diagnosis**:

```bash
# Verify init, dynamic linker, and shebang inside the rootfs
ls -la /mnt/target/sbin/init /mnt/target/lib64/ld-linux* 2>/dev/null || true
file /mnt/target/sbin/init

# Inspect the initramfs cpio archive contents
zstdcat dist/initramfs.img | cpio -tv | head -n 30
```

> [!CAUTION]
> Always check that `/bin`, `/sbin`, `/lib`, and `/lib64` symlinks match the expectations of your C library and init system. A broken `/lib64 -> usr/lib64` symlink causes every dynamically linked binary—including `/sbin/init`—to fail with `ENOENT` even when the binary itself exists.

## Bootloader and ISO Packaging Issues

### UEFI Firmware Drops to UEFI Shell

**Symptom**: Booting the ISO in QEMU with OVMF skips the bootloader and lands at `Shell>`.

**Root cause**:
1. The FAT32 EFI System Partition (ESP) image (`efiboot.img`) lacks `/EFI/BOOT/BOOTX64.EFI` (or `BOOTAA64.EFI` on ARM64).
2. `xorriso` did not register the El Torito EFI boot catalog entry (`-e efiboot.img -no-emul-boot -isohybrid-gpt-basdat`).
3. The ESP image was formatted as ext2/ext4 instead of FAT12/FAT16/FAT32.

**Diagnosis**: Inspect the generated ISO's El Torito catalog and EFI image contents without booting:

```bash
# List El Torito boot entries in the ISO
xorriso -indev dist/kestrel-2026.04-x86_64.iso -report_el_torito plain

# Inspect the embedded ESP FAT image inside the ISO
osirrox -indev dist/kestrel-2026.04-x86_64.iso -extract /boot/grub/efi.img /tmp/efi.img
mdir -i /tmp/efi.img ::/EFI/BOOT
```

### GRUB Fails to Find `grub.cfg` or Kernel

**Symptom**: GRUB loads and displays `grub>` rescue prompt instead of the boot menu.

**Root cause**: GRUB's embedded `prefix` points to a partition or directory path that does not match the ISO layout, or `grub-mkstandalone` / `grub-mkimage` omitted `iso9660`, `part_gpt`, `part_msdos`, `fat`, or `search_fs_uuid` modules.

**Fix**: Include a `search --no-floppy --fs-uuid --set=root <ISO_UUID>` or `search --no-floppy --label --set=root KESTREL_LIVE` stanza inside the early embedded GRUB config (`-c`), and ensure `xorriso` sets the exact matching volume label (`-V "KESTREL_LIVE"`).

## Root Filesystem and Runtime Failures

### Read-Only Root or Missing `/dev`, `/proc`, `/sys`

**Symptom**: Services fail to start with `Read-only file system`, or commands like `ps` and `ip` fail because `/proc` or `/sys` is empty.

**Root cause**: On a live ISO, SquashFS is inherently read-only. Without an `overlayfs` mount combining the read-only SquashFS lowerdir with a `tmpfs` upperdir and workdir, any write to `/etc`, `/var`, or `/run` fails. Additionally, `devtmpfs`, `proc`, and `sysfs` must be mounted before `switch_root` or by PID 1.

**Verification inside a live rescue shell**:

```bash
# Check active mounts and overlayfs status
cat /proc/mounts | grep -E 'overlay|squashfs|devtmpfs|proc|sysfs'
```

### Networking Fails After Boot

**Symptom**: `ip link` shows only `lo`, or `eth0`/`ens3` exists but has no IP address or DNS resolution.

**Root cause**: Missing kernel NIC driver (`CONFIG_E1000`, `CONFIG_VIRTIO_NET`, `CONFIG_R8169`), missing firmware blobs in `/lib/firmware`, `systemd-networkd` / `dhcpcd` service not enabled, or `/etc/resolv.conf` not symlinked to `/run/systemd/resolve/stub-resolv.conf`.

**Diagnosis**:

```bash
dmesg | grep -iE 'eth|enp|ens|virtio_net|firmware'
ip -br link show
systemctl status systemd-networkd systemd-resolved --no-pager
```

### Quick Diagnostic Reference

| Symptom | Most Likely Layer | First Command to Run |
| :--- | :--- | :--- |
| Drops to `Shell>` in UEFI | ISO / El Torito ESP | `xorriso -indev image.iso -report_el_torito plain` |
| Drops to `grub>` prompt | GRUB prefix / modules | `ls` and `echo $prefix $root` at `grub>` |
| `Kernel panic: VFS: Cannot open root` | Kernel drivers / initramfs | `grep -E 'ISO9660\|SQUASHFS\|VIRTIO' .config` |
| `Attempted to kill init!` | Missing `/sbin/init` or `ld.so` | `readelf -l /mnt/target/sbin/init` |
| Services fail with `EROFS` | Missing `overlayfs` in initramfs | `cat /proc/mounts` in live shell |
| `Permission denied` on `sudo`/`su` | Broken SUID bits in tarball/cpio | `ls -l /usr/bin/sudo` (must show `-rwsr-xr-x`) |
