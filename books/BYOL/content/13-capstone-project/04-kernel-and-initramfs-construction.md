---
title: Kernel and Initramfs Construction
---

# Kernel and Initramfs Construction

The Linux kernel (`6.10.2`) and early-userspace `initramfs` form the bridge between firmware/GRUB and the compressed SquashFS root filesystem. In BYOL Linux 1.0, the kernel must have built-in drivers for ISO9660, SquashFS, OverlayFS, `tmpfs`, `devtmpfs`, SATA/VirtIO block devices, and 8250 serial consoles so early boot never deadlocks waiting for a module stored inside the filesystem it is trying to mount.

```text
GRUB2 loads /boot/vmlinuz + /boot/initramfs.img
  │
  ▼
Linux 6.10.2 mounts devtmpfs, executes /init (PID 1 in initramfs)
  │
  ├──► Probe /dev/sr*, /dev/vd*, /dev/sd*, /dev/nvme* for /byol/rootfs.squashfs
  ├──► Mount /mnt/cdrom (ro) ──► Mount rootfs.squashfs at /mnt/ro (squashfs, ro)
  ├──► Mount tmpfs at /mnt/rw ──► Create /mnt/rw/{upper,work}
  └──► Mount overlayfs at /newroot ──► exec switch_root /newroot /sbin/init
```

## Configuring Linux 6.10.2 with a Reproducible Fragment

Start from `x86_64_defconfig` and apply a minimal configuration fragment (`byol.config`) using the kernel's `merge_config.sh` script. Storing configuration overrides as a versioned fragment rather than editing `.config` interactively keeps builds deterministic across machines.

```bash
source "$BYOL_ROOT/env.sh"
cd "$BYOL_ROOT/build/linux-6.10.2"
make mrproper

cat <<'EOF' > "$BYOL_ROOT/build/byol.config"
# Early userspace and device nodes
CONFIG_DEVTMPFS=y
CONFIG_DEVTMPFS_MOUNT=y
CONFIG_BLK_DEV_INITRD=y
CONFIG_RD_GZIP=y
CONFIG_RD_ZSTD=y

# Live media, SquashFS, and OverlayFS
CONFIG_ISO9660_FS=y
CONFIG_JOLIET=y
CONFIG_ZISOFS=y
CONFIG_VFAT_FS=y
CONFIG_NLS_CODEPAGE_437=y
CONFIG_NLS_ISO8859_1=y
CONFIG_TMPFS=y
CONFIG_TMPFS_POSIX_ACL=y
CONFIG_BLK_DEV_LOOP=y
CONFIG_SQUASHFS=y
CONFIG_SQUASHFS_XZ=y
CONFIG_SQUASHFS_ZSTD=y
CONFIG_OVERLAY_FS=y

# Storage controllers (QEMU VirtIO, IDE/PIIX, AHCI/SATA, NVMe)
CONFIG_BLK_DEV_SR=y
CONFIG_ATA=y
CONFIG_ATA_PIIX=y
CONFIG_SATA_AHCI=y
CONFIG_VIRTIO_PCI=y
CONFIG_VIRTIO_BLK=y
CONFIG_VIRTIO_NET=y
CONFIG_VIRTIO_CONSOLE=y
CONFIG_BLK_DEV_NVME=y

# Serial console for headless QEMU verification
CONFIG_SERIAL_8250=y
CONFIG_SERIAL_8250_CONSOLE=y

# EFI firmware support
CONFIG_EFI=y
CONFIG_EFI_STUB=y
CONFIG_FB_EFI=y
EOF

ARCH=x86_64 ./scripts/kconfig/merge_config.sh -m arch/x86/configs/x86_64_defconfig "$BYOL_ROOT/build/byol.config"
make ARCH=x86_64 olddefconfig
```

> [!NOTE]
> `CONFIG_BLK_DEV_LOOP=y` and `CONFIG_SQUASHFS=y` are built directly into `vmlinuz` (`=y`) rather than as loadable modules (`=m`). This eliminates any dependency on `/lib/modules` inside the `initramfs`.

## Cross-Compiling the Kernel and Modules

Compile the compressed kernel image (`bzImage`) and loadable modules using the `x86_64-byol-linux-musl-` cross-toolchain, then stage `vmlinuz` into `$BYOL_ROOT/iso-staging/boot/` and modules into `$SYSROOT`:

```bash
cd "$BYOL_ROOT/build/linux-6.10.2"
make ARCH=x86_64 CROSS_COMPILE="$TARGET-" bzImage modules

mkdir -p "$BYOL_ROOT/iso-staging/boot"
cp -v arch/x86/boot/bzImage "$BYOL_ROOT/iso-staging/boot/vmlinuz"

make ARCH=x86_64 CROSS_COMPILE="$TARGET-" INSTALL_MOD_PATH="$SYSROOT" modules_install
```

Confirm the kernel image is a valid x86_64 `bzImage`:

```bash
file "$BYOL_ROOT/iso-staging/boot/vmlinuz"
```

## Building a Static BusyBox for the Initramfs

The `initramfs` runs before `rootfs.squashfs` (and therefore before `/lib/ld-musl-x86_64.so.1`) is mounted. Compiling a dedicated static BusyBox binary for the `initramfs` keeps the archive compact (~1 MB) and self-contained.

```bash
cd "$BYOL_ROOT/build"
tar -xf "$BYOL_ROOT/sources/busybox-1.36.1.tar.bz2"
mv busybox-1.36.1 busybox-initramfs
cd busybox-initramfs

make distclean
make ARCH=x86_64 CROSS_COMPILE="$TARGET-" defconfig

# Enable static linking and disable glibc-specific utmp/rpc features
sed -i 's/^# CONFIG_STATIC is not set/CONFIG_STATIC=y/' .config
sed -i 's/^CONFIG_TC=y/# CONFIG_TC is not set/' .config
sed -i 's/^CONFIG_FEATURE_UTMP=y/# CONFIG_FEATURE_UTMP is not set/' .config
sed -i 's/^CONFIG_FEATURE_WTMP=y/# CONFIG_FEATURE_WTMP is not set/' .config
make ARCH=x86_64 CROSS_COMPILE="$TARGET-" oldconfig

make ARCH=x86_64 CROSS_COMPILE="$TARGET-"
```

Verify that the resulting binary has no dynamic library dependencies:

```bash
"$TARGET-readelf" -h busybox | grep Type
file busybox
```

`file busybox` must report `statically linked`.

## Writing the `/init` Script and Packing `initramfs.img`

Create the `initramfs` directory tree, install the static BusyBox binary and applet symlinks, and write an `/init` script that handles both normal live boot and `byol.rescue=1` emergency debugging.

```bash
INITRD="$BYOL_ROOT/build/initramfs"
rm -rf "$INITRD"
mkdir -p "$INITRD"/{bin,sbin,etc,proc,sys,dev,mnt/cdrom,mnt/ro,mnt/rw,newroot}

cp -v "$BYOL_ROOT/build/busybox-initramfs/busybox" "$INITRD/bin/busybox"
chmod 0755 "$INITRD/bin/busybox"

# Create essential applet symlinks for /init
for app in sh ash mount umount mkdir sleep switch_root cat grep ls mdev; do
  ln -s busybox "$INITRD/bin/$app"
done
```

Write `$INITRD/init`:

```bash
cat <<'EOF' > "$INITRD/init"
#!/bin/sh
export PATH=/bin:/sbin

mount -t proc none /proc
mount -t sysfs none /sys
mount -t devtmpfs none /dev

echo "BYOL Linux 1.0 initramfs starting..."

# Check for rescue flag on kernel command line
if grep -q 'byol\.rescue=1' /proc/cmdline; then
  echo "Rescue mode requested. Dropping to initramfs shell."
  exec /bin/sh
fi

# Bounded probe for slow optical/USB/VirtIO block devices
ROOTFS_DEV=""
for attempt in $(seq 1 20); do
  for dev in /dev/sr* /dev/vd* /dev/sd* /dev/nvme*n*; do
    [ -b "$dev" ] || continue
    if mount -o ro "$dev" /mnt/cdrom 2>/dev/null; then
      if [ -f /mnt/cdrom/byol/rootfs.squashfs ]; then
        ROOTFS_DEV="$dev"
        break 2
      fi
      umount /mnt/cdrom 2>/dev/null || true
    fi
  done
  sleep 0.5
done

if [ -z "$ROOTFS_DEV" ]; then
  echo "ERROR: Could not locate /byol/rootfs.squashfs on any block device."
  exec /bin/sh
fi

echo "Found live media on $ROOTFS_DEV"
mount -t squashfs -o loop,ro /mnt/cdrom/byol/rootfs.squashfs /mnt/ro || exec /bin/sh
mount -t tmpfs -o mode=0755 tmpfs /mnt/rw || exec /bin/sh
mkdir -p /mnt/rw/upper /mnt/rw/work

mount -t overlay overlay \
  -o lowerdir=/mnt/ro,upperdir=/mnt/rw/upper,workdir=/mnt/rw/work \
  /newroot || exec /bin/sh

# Hand off virtual filesystems and pivot to real /sbin/init
mkdir -p /newroot/proc /newroot/sys /newroot/dev /newroot/mnt/cdrom
mount --move /proc /newroot/proc
mount --move /sys /newroot/sys
mount --move /dev /newroot/dev
mount --move /mnt/cdrom /newroot/mnt/cdrom

exec switch_root /newroot /sbin/init
EOF

chmod 0755 "$INITRD/init"
```

Pack the `initramfs` using SVR4 `newc` format compressed with `gzip`:

```bash
cd "$INITRD"
find . -print0 | cpio --null -ov --format=newc | gzip -9 > "$BYOL_ROOT/iso-staging/boot/initramfs.img"
ls -lh "$BYOL_ROOT/iso-staging/boot/initramfs.img"
```

> [!WARNING]
> Always use `--format=newc` with `cpio`. The default `bin` or `odc` cpio formats are rejected by the Linux kernel's `initramfs` unpacker, producing a `Kernel panic - not syncing: VFS: Unable to mount root fs` error.

## Failure-Mode Analysis

| Symptom | Root Cause | Remediation |
| :--- | :--- | :--- |
| `Failed to execute /init (error -2)` or `-13` | `/init` lacks executable bit (`0755`), or `/bin/sh` symlink is missing | Run `chmod 0755 "$INITRD/init"` and verify `ls -l "$INITRD/bin/sh"` |
| `Kernel panic: VFS: Unable to mount root fs` | `initramfs.img` packed without `--format=newc`, or `CONFIG_BLK_DEV_INITRD` unset | Repack with `cpio --format=newc` and verify `CONFIG_BLK_DEV_INITRD=y` |
| `ERROR: Could not locate /byol/rootfs.squashfs` | Missing `CONFIG_ISO9660_FS=y` or storage controller driver (`CONFIG_ATA_PIIX`, `CONFIG_VIRTIO_BLK`) | Check `byol.config` was merged and test block devices inside rescue shell (`ls /dev`) |
| `overlayfs: workdir and upperdir must reside under the same mount` | `upper` and `work` directories placed on different filesystems | Ensure both `/mnt/rw/upper` and `/mnt/rw/work` are subdirectories of the same `tmpfs` mount |

Proceed to [Core Package Installation into Target RootFS](./05-core-packages-into-target-rootfs.md) to populate `$SYSROOT` with dynamically linked `musl` userland utilities and `byol-pkg`.
