---
title: 'Chapter 11: The Linux File Tree'
---

# Chapter 11: The Linux File Tree

The **Filesystem Hierarchy Standard (FHS)** defines where Linux distributions place binaries, configuration, logs, libraries, and virtual kernel interfaces so administrators and software know where to find them across Debian, Ubuntu, RHEL, and SUSE.

![The Linux Filesystem Hierarchy Standard](../../../images/diagram-linux-fhs-tree.svg)

## Core Top-Level Directories

| Directory | Purpose | Static or Variable? |
|-----------|---------|---------------------|
| `/` | Root of the entire virtual filesystem tree | — |
| `/bin`, `/sbin` | Essential user and admin binaries (on modern Debian 13, Ubuntu 26.04, and CentOS Stream 10, these are **usr-merged** symlinks to `/usr/bin` and `/usr/sbin`) | Static |
| `/etc` | Host-specific system configuration files (`passwd`, `fstab`, `ssh/`, `systemd/`) | Host config |
| `/usr` | Distribution-managed programs, libraries, headers, and docs (`/usr/bin`, `/usr/lib`, `/usr/share`, `/usr/local`) | Static / shareable |
| `/var` | Variable data that grows during operation: logs (`/var/log`), databases (`/var/lib`), caches (`/var/cache`), queues (`/var/spool`) | Variable |
| `/home`, `/root` | Regular users' home directories (`/home/<user>`) and root's home (`/root`) | User data |
| `/tmp`, `/run` | Temporary scratch files (`/tmp`, sticky bit `1777`) and boot-ephemeral runtime state (`/run`, PID files and sockets on `tmpfs`) | Ephemeral |
| `/boot` | Linux kernel images (`vmlinuz-*`), `initramfs`, and UEFI ESP (`/boot/efi`) | Boot |
| `/dev`, `/proc`, `/sys` | Virtual kernel filesystems for device nodes, live processes/kernel info, and hardware/cgroup sysfs hierarchy | Virtual (in-memory) |
| `/opt` | Self-contained third-party add-on packages | Static |
| `/mnt`, `/media` | Temporary manual mounts (`/mnt`) and removable media auto-mounts (`/media`) | Mountpoints |

Run `man 7 hier` on any Linux host for the complete FHS reference.
