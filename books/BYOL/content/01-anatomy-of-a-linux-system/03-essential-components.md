---
title: Essential Components Every Distro Needs
---

# Essential Components Every Distro Needs

A Linux distribution is a coordinated runtime stack built around a strict contract between hardware firmware, the Linux kernel, and userspace. Stripping away desktop environments, package GUIs, and convenience tools exposes the minimum viable set of components required for a system to boot, mount its root filesystem, spawn processes, manage devices, and talk to a network.

Understanding this baseline is essential before building a distribution from source, because omitting or misconfiguring any single layer halts boot before a shell ever appears.

## The Boot and Kernel Layer

Every distribution starts with a handoff from platform firmware to the kernel, followed by kernel initialization of hardware and early userspace.

### Firmware and Bootloader

On modern `x86_64` and `aarch64` servers and workstations, UEFI firmware initializes memory and storage, reads the GPT partition table, and loads an EFI binary from the EFI System Partition (ESP, formatted as FAT32). The bootloader—typically `systemd-boot`, `GRUB2`, or a Unified Kernel Image (UKI) executed directly by UEFI—loads the compressed kernel image (`vmlinuz` or `Image`) and an initial RAM filesystem (`initramfs`) into memory, passes the kernel command line (`root=...`, `rw`, `console=...`), and jumps to the kernel entry point.

### The Linux Kernel and Loadable Modules

The kernel image (`vmlinuz` on `x86_64`, `Image` or `Image.gz` on `aarch64`) contains the core scheduler, memory manager, Virtual File System (VFS), and any drivers compiled statically (`=y`). Drivers compiled as loadable modules (`=m`) live under `/lib/modules/<kernel-release>/` (or `/usr/lib/modules/<kernel-release>/` on `/usr`-merged systems), indexed by `modules.dep.bin` generated via `depmod`.

Hardware that requires proprietary microcode—such as Wi-Fi radios, GPUs, and modern NVMe/NIC controllers—also requires firmware blobs under `/lib/firmware` (or `/usr/lib/firmware`). Without these blobs, the kernel driver loads but fails initialization with `-ENOENT`.

### Early Userspace (`initramfs`)

A distribution kernel is generic: it cannot compile every filesystem, RAID, LVM, LUKS, and storage controller driver directly into `vmlinuz` without bloating the image. Instead, the bootloader loads a compressed `cpio` archive (`initramfs`) into a temporary RAM-based root (`tmpfs` or `rootfs`).

The kernel executes `/init` inside the `initramfs`, which:
1. Mounts `/proc`, `/sys`, and `/dev` (`devtmpfs`).
2. Loads the storage, encryption (`dm-crypt`), and filesystem modules needed to reach the real root device.
3. Unlocks encrypted volumes or assembles LVM/MDRAID arrays.
4. Mounts the real root filesystem at `/sysroot` (or `/newroot`).
5. Invokes `switch_root` to delete the `initramfs` contents, `chroot` into `/sysroot`, and `exec` the real `/sbin/init` as PID 1.

> [!NOTE]
> Embedded and single-purpose distributions with known hardware can omit the `initramfs` entirely by compiling the storage controller and root filesystem drivers directly into the kernel (`=y`) and passing `root=PARTUUID=...` on the kernel command line.

## The Userspace Runtime Layer

Once the kernel hands control to `/sbin/init` on the real root filesystem, every userspace binary depends on a small set of foundational libraries and virtual filesystems.

### C Standard Library and Dynamic Linker

Almost all Linux userspace binaries are dynamically linked against a C standard library (`libc`), which wraps raw kernel syscalls (`openat`, `clone`, `mmap`, `epoll_wait`) in POSIX APIs and provides `malloc`, `pthreads`, and DNS resolution.

- **glibc** (GNU C Library): Used by Debian, Fedora, Arch, and Ubuntu. Provides broad compatibility, NSS (Name Service Switch) plugins (`/etc/nsswitch.conf`), and `iconv` locales, at the cost of a larger footprint and tighter coupling to kernel/header versions.
- **musl**: Used by Alpine Linux and Void Linux (musl edition). Ships as a single `libc.so` that also acts as the dynamic linker (`/lib/ld-musl-x86_64.so.1`), prioritizing static linking, small binary size, and strict POSIX behavior.

Every dynamically linked ELF binary embeds the path to its dynamic linker in its `PT_INTERP` ELF program header. If that exact path does not exist in the root filesystem, the kernel returns `ENOENT` on `execve`, even though the binary file itself is present.

```bash
# Inspect the dynamic linker (PT_INTERP) and shared library dependencies of /bin/sh
readelf -l /bin/sh | grep -A1 INTERP
ldd /bin/sh
```

### Core POSIX Utilities and Shell

Userspace scripts, init units, and interactive recovery require a POSIX-compliant `/bin/sh` and standard file/text utilities (`ls`, `cp`, `mv`, `mount`, `umount`, `mkdir`, `grep`, `sed`, `awk`, `ps`). Distributions fulfill this in one of three ways:

| Implementation | Typical Distributions | Footprint | Notes |
| :--- | :--- | :--- | :--- |
| GNU Coreutils + Bash + util-linux | Debian, Fedora, Arch | ~40–80 MB | Full GNU extensions; standard scripts assume GNU flags |
| BusyBox | Alpine, Buildroot, initramfs | ~1–2 MB | Single multicall binary via symlinks; `ash` shell |
| Toybox / uutils-coreutils | Android, experimental distros | ~1–15 MB | Permissive licenses (0BSD/MIT); Rust-based `uutils` gaining adoption |

### PID 1 Init and Service Supervisor

The kernel spawns `/sbin/init` (or the path specified by `init=` on the kernel command line) as PID 1. PID 1 has two non-negotiable responsibilities:

1. **Reaping orphaned zombie processes**: Any process whose parent exits is reparented to PID 1, which must call `waitpid()` to clear its process table entry.
2. **Mounting virtual filesystems and supervising services**: Bringing up `/proc`, `/sys`, `/dev/pts`, `/run`, setting the hostname, and starting/restarting daemons.

If PID 1 ever exits or crashes, the kernel immediately panics with `Attempted to kill init!`. Production distributions use `systemd`, `OpenRC`, `runit`, or `s6`; minimal appliances sometimes use a custom static binary or `busybox init`.

### Virtual Filesystems

A Linux root filesystem on disk is incomplete without kernel-backed virtual filesystems mounted at runtime:

- `/proc` (`procfs`): Process table, kernel tunables (`/proc/sys`), memory stats, and `/proc/mounts`.
- `/sys` (`sysfs`): Kernel object model (`kobject`), hardware bus topology, block devices, and cgroup/power controls.
- `/dev` (`devtmpfs`) and `/dev/pts` (`devpts`): Device nodes created by the kernel and pseudoterminals for shells/SSH.
- `/run` (`tmpfs`): Ephemeral runtime state (PID files, sockets, `udev` database) cleared on every reboot.
- `/sys/fs/cgroup` (`cgroup2`): Unified cgroup v2 hierarchy used by `systemd` and container runtimes (`containerd`, `podman`) for CPU, memory, and I/O isolation.

## Hardware, Networking, and Security Baseline

Beyond booting to a shell, a usable distribution needs dynamic device handling, network configuration, and a security/identity baseline.

### Device and Event Management (`udev`)

While `devtmpfs` creates basic device nodes automatically, userspace still needs persistent symlinks (`/dev/disk/by-uuid/...`), permission/ownership rules (`/dev/kvm`, `/dev/dri/*`), and automatic kernel module loading (`modalias`) when hardware is hotplugged.

`systemd-udevd` (or `eudev` / BusyBox `mdev` on non-systemd distributions) listens on a `PF_NETLINK` (`NETLINK_KOBJECT_UEVENT`) socket for kernel `uevent` messages, matches them against `/usr/lib/udev/rules.d` and `/etc/udev/rules.d`, and triggers module loads or helper scripts.

### Networking and Name Resolution

At minimum, a distribution requires:
- **Netlink configuration tools**: `iproute2` (`ip addr`, `ip route`, `ip link`) or BusyBox `ip` to configure interfaces and routing tables in the kernel.
- **Name resolution**: `/etc/hosts` and `/etc/resolv.conf` (managed statically, by DHCP clients like `dhcpcd`, or by `systemd-resolved`).
- **Network manager** (for dynamic environments): `systemd-networkd`, `NetworkManager`, or `ifupdown`.

### Identity, Security, and Trust Store

Even single-user or container-focused distributions need a baseline identity and cryptographic trust configuration:

- **Identity files**: `/etc/passwd`, `/etc/group`, and `/etc/shadow` (at minimum defining `root` and `nobody`), plus `/etc/nsswitch.conf` on glibc systems.
- **Privilege & authentication**: `PAM` (Pluggable Authentication Modules) for login/SSH/sudo on full distributions, and Linux capabilities (`libcap`) for unprivileged service hardening.
- **TLS Root Certificates**: `/etc/ssl/certs/ca-certificates.crt` (provided by `ca-certificates`). Without a root CA bundle, `curl`, package managers, and TLS clients reject every HTTPS connection.
- **Time synchronization**: Accurate wall-clock time via NTP (`systemd-timesyncd` or `chrony`)—essential because TLS certificate validation and package signature checks fail when the system clock is wrong (common on boards without a battery-backed RTC like a Raspberry Pi).

## Verifying the Minimal Runtime Closure

You can audit the essential runtime components on any running Linux system with a single inspection script:

```bash
#!/usr/bin/env bash
set -euo pipefail

echo "=== Kernel & Arch ==="
uname -srm

echo "=== PID 1 ==="
ps -p 1 -o pid=,comm=,args=

echo "=== Dynamic Linker for /bin/sh ==="
readelf -l "$(readlink -f /bin/sh)" | awk '/Requesting program interpreter/{print $NF}' | tr -d ']'

echo "=== Core Virtual Filesystems ==="
findmnt -n -o TARGET,FSTYPE /proc /sys /dev /run /sys/fs/cgroup

echo "=== TLS CA Bundle ==="
ls -lh /etc/ssl/certs/ca-certificates.crt /etc/pki/tls/certs/ca-bundle.crt 2>/dev/null || true
```

## Common Failure Modes

When assembling a root filesystem from scratch, missing or mismatched essential components produce characteristic failures:

| Symptom | Root Cause | Fix |
| :--- | :--- | :--- |
| `Kernel panic - not syncing: VFS: Unable to mount root fs` | Storage controller or root filesystem driver built as `=m` without an `initramfs`, or wrong `root=` UUID | Build driver as `=y` or include it in `initramfs` and verify `root=PARTUUID=...` |
| `Warning: unable to open an initial console` | `/dev/console` missing and `CONFIG_DEVTMPFS_MOUNT` disabled | Enable `CONFIG_DEVTMPFS=y` and `CONFIG_DEVTMPFS_MOUNT=y`, or mount `devtmpfs` in `/init` |
| `exec /sbin/init: No such file or directory` (when file exists) | Missing `PT_INTERP` dynamic linker (e.g., `/lib/ld-linux-x86-64.so.2`) or wrong architecture | Copy the exact dynamic linker and shared libraries shown by `readelf -l` and `ldd` |
| `Kernel panic - not syncing: Attempted to kill init!` | PID 1 exited (for example, shell script finished or missing shared library) | Ensure PID 1 stays in the foreground (`exec` the supervisor) and verify all library deps |
| `x509: certificate signed by unknown authority` / TLS failures | Missing `/etc/ssl/certs/ca-certificates.crt` or system clock stuck in 1970 | Install `ca-certificates` (`update-ca-certificates`) and enable NTP or set RTC |

## Summary Checklist

- **Boot**: UEFI/bootloader -> `vmlinuz` + `initramfs` -> `switch_root`.
- **Execution**: `libc` + dynamic linker (`PT_INTERP`) + `/bin/sh` + coreutils.
- **Control**: PID 1 init + `udev` + `/proc`, `/sys`, `/dev`, `/run`, `/sys/fs/cgroup`.
- **Operations**: `iproute2` + `/etc/resolv.conf` + `/etc/passwd` + `ca-certificates` + package/update mechanism.

With this baseline established, the next step is examining how real-world distributions organize these components on disk in [Case Study: Comparing Debian, Arch, Alpine, and Fedora Layouts](04-case-study-comparing-layouts.md).
