---
title: 'Troubleshooting: Init System Failures'
---

# Troubleshooting: Init System Failures

Init failures occur in the narrow handoff window after the kernel mounts a root filesystem (or unpacks an initramfs) and executes PID 1. Unlike kernel panics caused by missing storage drivers, an init failure means the kernel reached userspace—or tried to exec PID 1—and either PID 1 crashed, hung on a dependency or device, or failed to spawn a usable console.

## Triage Along the Boot Handoff

Diagnose init failures by isolating which stage failed:

1. **Kernel exec of PID 1 failed**: The kernel panics immediately with `Attempted to kill init!` or `No working init found`.
2. **PID 1 started, early mounts or devices stalled**: Boot output stops mid-stream (e.g., waiting 90 seconds for a UUID device or failing to mount `/sys` or `/dev`).
3. **Service manager loop or unit failure**: Services crash-loop, ordering cycles drop units, or `getty` never spawns on the active console.

For failures that happen *before* the kernel locates the root filesystem or runs `/init`, see [Troubleshooting: Boot Chain Failures](../04-boot-process-and-bootloaders/05-troubleshooting-boot-chain-failures.md) and [Troubleshooting Kernel Panics](../02-understanding-the-linux-kernel/04-troubleshooting-kernel-panics.md).

## Decoding `Attempted to kill init!` Panics

When PID 1 exits, the kernel cannot continue and triggers a panic:

```text
Kernel panic - not syncing: Attempted to kill init! exitcode=0x00007f00
```

The hexadecimal `exitcode` follows standard POSIX `wait(2)` status encoding: the upper byte (`(code >> 8) & 0xff`) is the exit status, and the lower 7 bits (`code & 0x7f`) are the terminating signal.

| `exitcode` | Decoded Cause | Typical Root Cause in Custom Builds |
| :--- | :--- | :--- |
| `0x00007f00` | Exit status `127` | Missing ELF dynamic linker (e.g., `/lib/ld-musl-x86_64.so.1` or `/lib64/ld-linux-x86-64.so.2`) or missing shared library (`libsystemd-shared`, `libc.so.6`). |
| `0x00007e00` | Exit status `126` | `/sbin/init` exists but lacks execute permissions (`chmod +x`), or its `#!` interpreter path is missing. |
| `0x0000000b` | Signal `11` (`SIGSEGV`) | ABI mismatch, corrupted binary, or uninitialized `/dev`/`/proc` dereference in custom C `init`. |
| `0x00000004` | Signal `4` (`SIGILL`) | Binary compiled with CPU instructions (`-march=native`, AVX2) unsupported by the target VM/CPU. |
| `0x00000100` | Exit status `1` | `init` ran and intentionally exited (e.g., `/etc/inittab` missing or `switch_root` failed). |

### Verifying the Init Binary Offline

Mount the target rootfs (or unpack the initramfs) on the host and inspect the ELF interpreter and dynamic dependencies before booting:

```bash
# Check ELF architecture, interpreter path, and static/dynamic status
file /mnt/target/sbin/init
readelf -l /mnt/target/sbin/init | grep -A1 INTERP

# Verify every required shared library exists inside the target rootfs
chroot /mnt/target /bin/sh -c 'ldd /sbin/init' || true
```

> [!WARNING]
> Never run host `ldd /mnt/target/sbin/init` without `chroot`. Host `ldd` searches the host's `/lib` and `/usr/lib`, masking missing libraries inside `/mnt/target`.

## Emergency Shell Recovery via Kernel Command Line

When PID 1 crashes or hangs, override it at the bootloader prompt (GRUB `e` key or QEMU `-append`) to drop directly into a root shell:

- **Bypass init completely**: Append `init=/bin/sh` (or `rdinit=/bin/sh` if debugging an initramfs).
- **systemd emergency/rescue targets**: Append `systemd.unit=emergency.target` (minimal shell before local mounts) or `systemd.unit=rescue.target` (mounts local filesystems, skips multi-user services).
- **Verbose systemd console logging**: Append `systemd.log_level=debug systemd.log_target=console console=ttyS0,115200` so every unit state transition prints to the serial console.

Inside an `init=/bin/sh` shell, the root filesystem is mounted read-only and `/proc`, `/sys`, and `/dev` may be empty. Prepare the environment before inspecting or repairing files:

```bash
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev 2>/dev/null || true
mount -o remount,rw /
```

## Diagnosing systemd Failures

### Ordering Cycles and Dropped Units

If systemd detects a circular dependency (`Before=` / `After=` loop), it logs an error and removes a job from the boot transaction, which can silently skip networking, mounts, or login prompts:

```text
systemd[1]: basic.target: Found ordering cycle on local-fs.target/start
systemd[1]: basic.target: Breaking ordering cycle by deleting job custom-mount.service/start
```

Inspect and validate unit graphs offline or from a rescue shell:

```bash
# Static validation of all unit files, paths, and ordering
systemd-analyze verify /etc/systemd/system/*.service

# Inspect boot time bottlenecks and the critical dependency chain
systemd-analyze blame
systemd-analyze critical-chain

# List failed units and inspect full journal output for a unit
systemctl --failed
journalctl -u <unit-name>.service -b --no-pager
```

### 90-Second Device and Mount Timeouts

A common hang prints `A start job is running for /dev/disk/by-uuid/... (1min 12s / 1min 30s)` and then drops to `emergency.target`. This happens when `/etc/fstab` references a UUID, swap partition, or network share that is absent or whose kernel driver was omitted from the initramfs.

Fix non-critical mounts in `/etc/fstab` with `nofail` and a bounded timeout:

```text
UUID=1234-ABCD  /mnt/data  ext4  defaults,nofail,x-systemd.device-timeout=10s  0  2
```

### Sandboxing Denials and `start-limit-hit`

Services hardened with `ProtectSystem=strict`, `PrivateTmp=yes`, or `CapabilityBoundingSet=` fail with `Permission denied` (`EACCES`) or `Operation not permitted` (`EPERM`) even when running as `root`. After five rapid restarts in 10 seconds, systemd stops retrying and marks the unit `failed (Result: start-limit-hit)`.

Check `journalctl -xeu <service>` for the exact syscall or path error, grant explicit writable paths (`ReadWritePaths=/var/lib/myservice`), and reset the failure counter before restarting:

```bash
systemctl reset-failed <service>.service
systemctl start <service>.service
```

## Diagnosing OpenRC and BusyBox Init Failures

### OpenRC Crashed State and Stale `deptree`

OpenRC tracks service state in `/run/openrc/`. If a daemon dies abruptly or is killed outside `rc-service`, OpenRC marks it `crashed` and refuses subsequent `start` calls until the state is cleared:

```bash
# View all services and their current state (started, stopped, crashed)
rc-status -a

# Clear stale crashed state without running the stop() function
rc-service <service> zap
rc-service <service> start

# Force regeneration of the dependency cache if init scripts changed
rm -f /run/openrc/deptree
rc-update -u
```

If OpenRC fails during early boot with read-only filesystem errors on `/run/openrc`, verify that `/run` is mounted as a writable `tmpfs` before `openrc sysinit` runs, or that `/lib/rc/init.d` is symlinked properly.

### BusyBox Init Silent Console or Missing TTY

When a BusyBox system boots without kernel panics but never displays a shell prompt:

1. **Kernel console mismatch**: The kernel `console=` parameter does not match the `id` field in `/etc/inittab`. For example, QEMU `-nographic` attaches to `ttyS0`, whereas `/etc/inittab` only defines `tty1::respawn:...`.
2. **Missing device nodes**: `CONFIG_DEVTMPFS_MOUNT=y` is disabled in the kernel and `/etc/init.d/rcS` failed to run `mount -t devtmpfs devtmpfs /dev` before `init` opened `ttyS0`.
3. **CRLF line endings**: Editing `/etc/init.d/rcS` or `/etc/inittab` with Windows line endings (`\r\n`) causes `#!/bin/sh\r: not found`—invisible in many editors. Check with `head -n1 /mnt/target/etc/init.d/rcS | od -c`.

> [!TIP]
> Always test custom rootfs and init changes under QEMU with `-append "console=ttyS0" -nographic` first. Serial console output captures every kernel and userspace line directly in your terminal, including panic traces that scroll off a virtual VGA screen.
