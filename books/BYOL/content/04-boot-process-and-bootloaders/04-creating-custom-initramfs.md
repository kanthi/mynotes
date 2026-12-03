---
title: Creating a Custom Initramfs
---

# Creating a Custom Initramfs

The Linux kernel can mount a simple, uncompressed root partition directly if the disk controller driver and filesystem driver are built statically into `vmlinuz` (`=y`). The moment a distribution introduces modular drivers (`=m`), `UUID=` or `LABEL=` root resolution, LUKS2 full-disk encryption, LVM, software RAID, or network-backed root filesystems, the kernel needs early userspace before it can mount `/`. That early userspace is the **initramfs** (initial RAM filesystem).

## `initrd` vs. `initramfs`

Although bootloaders and kernel parameters still use the historical term `initrd` (`initrd=` on the kernel command line), Linux 2.6+ uses `initramfs`:

- **Legacy `initrd`:** A fixed-size filesystem image (such as `ext2`) loaded into a `/dev/ram0` block device, incurring double caching in the kernel page cache and requiring a fixed size allocation.
- **Modern `initramfs`:** One or more concatenated SVR4 `newc` cpio archives extracted directly into the kernel's in-memory `rootfs` (`tmpfs` or `ramfs`). It grows dynamically, requires no block device driver, and is freed completely when `switch_root` transitions to the real root filesystem.

## Anatomy of a Production Initramfs Image

A modern `initramfs` image on x86_64 typically consists of two concatenated cpio archives in a single file:

1. **Uncompressed early microcode archive:** The kernel's early microcode loader (`CONFIG_MICROCODE`) scans the *uncompressed* start of the initramfs before initializing compression codecs, looking for `kernel/x86/microcode/AuthenticAMD.bin` or `GenuineIntel.bin`.
2. **Compressed main rootfs archive:** Compressed with `zstd` (the 2025–2026 default for fast decompression), `lz4`, or `xz`, containing `/init`, shared libraries, `udev` or `busybox`, and required `.ko` kernel modules.

```text
initramfs.img
├── [cpio 1: uncompressed newc]
│   └── kernel/x86/microcode/GenuineIntel.bin
└── [cpio 2: zstd-compressed newc]
    ├── init                  (mode 0755, PID 1 in early userspace)
    ├── bin/busybox
    ├── lib/modules/<kver>/...
    ├── dev/  proc/  sys/  run/  sysroot/
    └── ...
```

> [!IMPORTANT]
> If you compress the entire initramfs including the microcode archive, the kernel will silently skip early CPU microcode loading. Always prepend the uncompressed microcode cpio before the compressed main cpio (`cat ucode.cpio main.cpio.zst > initramfs.img`).

## Building a Minimal BusyBox Initramfs from Scratch

Constructing an `initramfs` by hand clarifies every step that tools like `dracut` and `mkinitcpio` automate. The following script builds a self-contained `initramfs` using a statically linked `busybox` binary, mounts kernel virtual filesystems, parses `root=` and `init=` from `/proc/cmdline`, mounts the target root filesystem, and hands off PID 1 via `switch_root`.

### Step 1: Create the Staging Directory and Install BusyBox

```bash
#!/usr/bin/env bash
set -euo pipefail

WORK="/tmp/custom-initramfs"
rm -rf "$WORK"
mkdir -p "$WORK"/{bin,sbin,etc,proc,sys,dev,run,sysroot,lib/modules}

# Copy a statically linked busybox binary (verify with `file $(which busybox)`)
cp "$(command -v busybox)" "$WORK/bin/busybox"

# Populate essential applet symlinks
for cmd in sh mount umount mkdir mknod switch_root sleep blkid modprobe insmod cat grep awk; do
    ln -s busybox "$WORK/bin/$cmd"
done
```

> [!NOTE]
> If your `busybox` binary is dynamically linked (check with `ldd $(which busybox)`), you must also copy its `PT_INTERP` dynamic linker (e.g., `/lib64/ld-linux-x86-64.so.2` or `/lib/ld-musl-x86_64.so.1`) and `libc.so.6` into `$WORK` at matching paths, or the kernel will panic with `Failed to execute /init (error -2)`.

### Step 2: Write `/init`

The `/init` script runs as PID 1. It must never exit; exiting PID 1 causes an immediate `Kernel panic - not syncing: Attempted to kill init!`.

```bash
cat <<'EOF' > "$WORK/init"
#!/bin/sh
export PATH=/bin:/sbin

# Mount kernel virtual filesystems
mount -t proc     proc     /proc
mount -t sysfs    sysfs    /sys
mount -t devtmpfs devtmpfs /dev
mount -t tmpfs    tmpfs    /run

# Redirect console if needed and parse kernel command line
ROOT_DEV=""
ROOT_FLAGS="ro"
REAL_INIT="/sbin/init"
ROOT_WAIT=0

for arg in $(cat /proc/cmdline); do
    case "$arg" in
        root=*)      ROOT_DEV="${arg#root=}" ;;
        rootflags=*) ROOT_FLAGS="${arg#rootflags=}" ;;
        init=*)      REAL_INIT="${arg#init=}" ;;
        rw)          ROOT_FLAGS="rw" ;;
        ro)          ROOT_FLAGS="ro" ;;
        rootwait)    ROOT_WAIT=1 ;;
    esac
done

rescue_shell() {
    echo "initramfs: $1"
    echo "Dropping to emergency shell. Type 'exit' to reboot."
    exec /bin/sh
}

[ -n "$ROOT_DEV" ] || rescue_shell "No root= parameter specified on kernel command line."

# Wait for slow USB/NVMe/virtio devices if requested
TRIES=0
while true; do
    RESOLVED_DEV="$ROOT_DEV"
    case "$ROOT_DEV" in
        UUID=*|PARTUUID=*|LABEL=*)
            RESOLVED_DEV="$(blkid -t "$ROOT_DEV" -o device 2>/dev/null | head -n1)"
            ;;
    esac

    if [ -n "$RESOLVED_DEV" ] && [ -b "$RESOLVED_DEV" ]; then
        break
    fi

    TRIES=$((TRIES + 1))
    if [ "$ROOT_WAIT" -eq 0 ] && [ "$TRIES" -ge 50 ]; then
        rescue_shell "Timed out waiting for root device: $ROOT_DEV"
    fi
    sleep 0.1
done

mount -o "$ROOT_FLAGS" "$RESOLVED_DEV" /sysroot || rescue_shell "Failed to mount $RESOLVED_DEV"
[ -x "/sysroot${REAL_INIT}" ] || rescue_shell "Target init $REAL_INIT not found or not executable"

# Clean up virtual mounts before switching root; real init will remount them
umount /proc /sys /dev /run

# exec preserves PID 1 while switch_root wipes rootfs and chroots into /sysroot
exec switch_root /sysroot "$REAL_INIT"
EOF
chmod 0755 "$WORK/init"
```

### Step 3: Pack the `newc` CPIO Archive

Always pass `-H newc` and `--owner=0:0` (`-R 0:0` in GNU `cpio`) so file ownership inside the archive does not leak your build user's UID/GID:

```bash
(
    cd "$WORK"
    find . -print0 | cpio --null -ov --format=newc -R 0:0 | zstd -19 -T0 > /tmp/initramfs-custom.img
)
```

## Testing in QEMU Without a Disk Image

You can verify `/init` and early userspace behavior in seconds using QEMU's `-kernel` and `-initrd` flags, bypassing the bootloader entirely:

```bash
qemu-system-x86_64 \
  -m 512M \
  -kernel "/boot/vmlinuz-$(uname -r)" \
  -initrd /tmp/initramfs-custom.img \
  -nographic \
  -append "console=ttyS0 rdinit=/init"
```

Because no block device is attached in this test invocation, `/init` will print `No root= parameter specified` and drop cleanly into the interactive emergency shell on `ttyS0` (exit QEMU with `Ctrl-A` then `X`). Attach a `-drive file=/tmp/byol-disk.img,format=raw,if=virtio` and pass `root=/dev/vda2` to test the full `switch_root` transition.

## Production Initramfs Generators (2025–2026)

Custom BusyBox scripts are ideal for minimal appliances and embedded systems, while general-purpose distributions rely on automated generators that resolve kernel module dependencies (`modules.dep`), `udev` rules, `systemd-cryptsetup`, and firmware blobs:

| Generator | Architecture | Key Characteristics |
| :--- | :--- | :--- |
| **`dracut`** | Modular shell/systemd | Default on Fedora, RHEL, openSUSE. Supports `--hostonly` (slim) and generic images, `systemd` in initrd, and `--uefi` UKI output. |
| **`mkinitcpio`** | Hook-based bash | Default on Arch Linux. Clean hook ordering (`systemd` or `udev`, `encrypt`/`sd-encrypt`, `filesystems`) and built-in UKI generation via presets. |
| **`initramfs-tools`** | Script hooks | Traditional Debian/Ubuntu generator (`update-initramfs`). Broad hardware support, slower generation. |
| **`booster`** | Compiled Go binary | Fast initramfs generator inspired by `distri`. Produces tiny, fast-booting archives with minimal shell overhead. |

## Common Initramfs Failure Modes

- **Silent hang immediately after `Freeing unused kernel image memory`:** Either `/dev/console` is missing and `devtmpfs` failed to mount, or `/init` lacks executable permissions (`chmod 0755`) or has CRLF line endings. Check with `zstdcat initramfs.img | cpio -tv | grep ' init$'`.
- **Wrong cpio format (`Kernel panic: VFS: Unable to mount root fs`):** Packing with `cpio -H bin` or `ustar` instead of `-H newc` causes the kernel's `initramfs` unpacker to ignore the archive silently.
- **`switch_root: can't execute '/sbin/init': No such file or directory`:** Usually caused by a broken absolute symlink in `/sysroot` (for example, `/sbin/init -> /lib/systemd/systemd` when `/sysroot/lib/systemd/systemd` is missing or its `PT_INTERP` dynamic linker is absent).
- **Compression mismatch:** Using `zstd` compression when the kernel was built without `CONFIG_RD_ZSTD=y` causes the kernel to fail unpacking the cpio before `/init` ever runs. Verify supported decompression codecs in `/boot/config-$(uname -r)` (`grep CONFIG_RD_`).
