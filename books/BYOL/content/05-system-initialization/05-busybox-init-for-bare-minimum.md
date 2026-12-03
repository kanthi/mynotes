---
title: BusyBox Init for Bare-Minimum Systems
---

# BusyBox Init for Bare-Minimum Systems

BusyBox `init` is the smallest practical PID 1 implementation for Linux systems: a single-binary, C-compiled applet that mounts no filesystems on its own, reads a single flat configuration file (`/etc/inittab`), reaps orphaned zombie processes, and spawns boot scripts and terminal sessions. In embedded appliances, rescue initramfs images, and minimal container or microVM root filesystems, BusyBox `init` delivers a deterministic boot path in under 100 KB of code—with none of the cgroup, D-Bus, or socket-activation machinery required by full service managers.

## How BusyBox Init Works as PID 1

When the kernel finishes initializing drivers and mounting the root filesystem (or unpacking the initramfs), it executes `/init` (for initramfs) or `/sbin/init` (for real root filesystems) as PID 1. In a BusyBox-based rootfs, `/sbin/init` is a symlink or hardlink to `/bin/busybox`. BusyBox inspects `argv[0]`, dispatches to `init_main()`, and enters a minimal lifecycle loop:

1. **Console initialization**: Opens `/dev/console` (or the device specified by `console=` on the kernel command line) and duplicates file descriptors 0, 1, and 2. If `TERM` is unset, it defaults to `linux` (or `vt102` on serial consoles).
2. **Signal setup**: Installs handlers for `SIGUSR1` (halt), `SIGUSR2` (poweroff), `SIGTERM` (reboot), `SIGHUP` (reload `/etc/inittab`), `SIGINT` (Ctrl-Alt-Del), `SIGQUIT` (re-exec PID 1), and `SIGTSTP` (pause respawning).
3. **Table parsing**: Reads `/etc/inittab` if `CONFIG_FEATURE_USE_INITTAB=y` was enabled at build time; otherwise, falls back to a compiled-in default action table.
4. **Action execution**: Runs `sysinit` entries synchronously, then `wait` entries synchronously, then `once` entries asynchronously, and finally enters an infinite loop that spawns `respawn`/`askfirst` processes and calls `waitpid(-1, ...)` to reap exited children.

> [!NOTE]
> Unlike System V `init`, BusyBox `init` does not implement runlevels (`0`–`6`). There is no `/sbin/telinit`, no `/etc/rcN.d/` directory traversal, and no runlevel transition state machine.

## Configuring `/etc/inittab`

Each non-comment line in `/etc/inittab` uses four colon-delimited fields:

```text
<id>:<runlevels>:<action>:<process>
```

BusyBox parses these fields differently from SysVinit:

| Field | SysVinit Meaning | BusyBox `init` Meaning |
| :--- | :--- | :--- |
| `id` | Arbitrary 1–4 character tag | Controlling TTY device under `/dev/` (empty means `/dev/console`) |
| `runlevels` | Runlevels where entry applies | **Completely ignored** (left empty by convention) |
| `action` | Lifecycle trigger keyword | One of 8 supported BusyBox action keywords |
| `process` | Command to execute | Executable path and arguments (run via `/bin/sh -c` only if shell metacharacters are present, or directly via `execvp`) |

### Supported Action Keywords

BusyBox `init` executes actions in strict phase order:

- `sysinit`: Executed first at boot, before any other action. `init` waits for completion. Typically points to `/etc/init.d/rcS`.
- `wait`: Executed after `sysinit` completes; `init` blocks until the process exits.
- `once`: Executed asynchronously after `wait` entries finish; `init` does not wait and does not restart it on exit.
- `respawn`: Started asynchronously after `once` entries; restarted automatically whenever it exits. BusyBox sleeps 1 second before respawning to limit tight crash loops.
- `askfirst`: Identical to `respawn`, except `init` prints `Please press Enter to activate this console.` and blocks on a newline before execing the process. Useful for serial consoles that are not always attached.
- `ctrlaltdel`: Executed when `init` receives `SIGINT` (sent by the kernel on Ctrl-Alt-Del when `ctrlaltdel` trapping is enabled).
- `shutdown`: Executed in reverse order just before halting, powering off, or rebooting.
- `restart`: Executed instead of rebooting when `init` receives `SIGQUIT` (used for live in-place `init` upgrades or pivot transitions).

A production minimal `/etc/inittab` for an x86_64 or ARM64 appliance with both a virtual terminal and a serial console looks like this:

```text
# /etc/inittab - BusyBox init configuration
::sysinit:/etc/init.d/rcS
::wait:/bin/sh -c 'echo "System initialization complete"'

# Interactive login on primary virtual terminal and serial console
tty1::respawn:/sbin/getty 38400 tty1
ttyS0::askfirst:/sbin/getty -L 115200 ttyS0 vt100

# System lifecycle hooks
::ctrlaltdel:/sbin/reboot
::shutdown:/bin/umount -a -r
::shutdown:/sbin/swapoff -a
```

> [!WARNING]
> If `/etc/inittab` is missing or unreadable, BusyBox falls back to running `/etc/init.d/rcS` as `sysinit`, `/bin/sh` as `askfirst` on the console, and `tty2`/`tty3`/`tty4` `askfirst` shells. Never rely on the compiled-in fallback in production—it spawns unauthenticated root shells on virtual terminals.

## Early Userspace Boot Script (`/etc/init.d/rcS`)

Because BusyBox `init` mounts nothing before starting `sysinit`, `/etc/init.d/rcS` is responsible for establishing the entire runtime environment: virtual kernel filesystems, device nodes, writable state directories, loopback networking, and daemon startup.

```bash
#!/bin/sh
set -eu

# 1. Mount virtual kernel filesystems
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev

# 2. Create /dev/pts and /dev/shm for pseudoterminals and POSIX shared memory
mkdir -p /dev/pts /dev/shm
mount -t devpts devpts /dev/pts -o gid=5,mode=0620
mount -t tmpfs tmpfs /dev/shm -o mode=1777

# 3. Ephemeral runtime and temporary storage
mount -t tmpfs tmpfs /run -o mode=0755,nosuid,nodev
mount -t tmpfs tmpfs /tmp -o mode=1777,nosuid,nodev

# 4. Populate dynamic device nodes and register hotplug handler with mdev
echo /sbin/mdev > /proc/sys/kernel/hotplug
mdev -s

# 5. Remount root read-write if booted read-only (skip if root is initramfs/tmpfs)
if grep -q ' / [^ ]* ro,' /proc/mounts; then
    mount -o remount,rw /
fi

# 6. Apply sysctl tuning, hostname, and loopback interface
[ -f /etc/sysctl.conf ] && sysctl -p /etc/sysctl.conf >/dev/null
[ -f /etc/hostname ] && hostname -F /etc/hostname
ip link set lo up

# 7. Start local services sequentially
if [ -d /etc/init.d ]; then
    for script in /etc/init.d/S[0-9][0-9]*; do
        [ -x "$script" ] && "$script" start
    done
fi
```

### Device Management with `mdev`

Full-featured distributions run `systemd-udevd` or `eudev` to handle kernel uevents over netlink. BusyBox provides `mdev`, a lightweight alternative that operates in two modes:

- **Coldplug (`mdev -s`)**: Scans `/sys/class` and `/sys/block` at boot and creates missing `/dev` nodes according to `/etc/mdev.conf` (useful when `devtmpfs` is disabled or custom ownership/permissions/symlinks are needed).
- **Hotplug (`/proc/sys/kernel/hotplug` or `mdev -d`)**: Writing `/sbin/mdev` to `/proc/sys/kernel/hotplug` causes the kernel to fork `/sbin/mdev` on every `add`/`remove` uevent. On systems with high device-churn (USB hubs, virtual NICs), running `mdev -d` as a persistent netlink daemon avoids fork storms.

## Signal Handling and Clean Shutdown

BusyBox `reboot`, `halt`, and `poweroff` applets do **not** call the `reboot(2)` syscall by default. Instead, they send a signal to PID 1:

| Command | Signal Sent to PID 1 | BusyBox `init` Action |
| :--- | :--- | :--- |
| `halt` | `SIGUSR1` | Runs `shutdown` entries, `sync()`, calls `reboot(RB_HALT_SYSTEM)` |
| `poweroff` | `SIGUSR2` | Runs `shutdown` entries, `sync()`, calls `reboot(RB_POWER_OFF)` |
| `reboot` | `SIGTERM` | Runs `shutdown` entries, `sync()`, calls `reboot(RB_AUTOBOOT)` |

If PID 1 is **not** BusyBox `init` (for example, inside an initramfs where PID 1 is a `/init` shell script before `switch_root`, or in a container), running `reboot` sends `SIGTERM` to a shell that ignores it, appearing to hang silently. In those contexts, pass `-f` (`reboot -f` or `poweroff -f`) to invoke the `reboot(2)` syscall directly—after manually calling `sync` and unmounting writable filesystems.

## Building and Booting a Bare-Minimum BusyBox System

You can verify a complete BusyBox `init` rootfs from scratch using a static BusyBox binary (or one built with musl) and QEMU. For the initramfs packing mechanics, see [Creating a Custom Initramfs](../04-boot-process-and-bootloaders/04-creating-custom-initramfs.md).

```bash
# Create an isolated rootfs workspace
WORKDIR=$(mktemp -d)
ROOTFS="$WORKDIR/rootfs"
mkdir -p "$ROOTFS"/{bin,sbin,etc/init.d,proc,sys,dev,run,tmp,root}

# Install static busybox and generate applet symlinks
cp "$(command -v busybox)" "$ROOTFS/bin/busybox"
chmod 0755 "$ROOTFS/bin/busybox"
"$ROOTFS/bin/busybox" --install -s "$ROOTFS/bin"

# BusyBox init expects /sbin/init (and /init for initramfs)
ln -sf ../bin/busybox "$ROOTFS/sbin/init"
ln -sf bin/busybox "$ROOTFS/init"
ln -sf ../bin/busybox "$ROOTFS/sbin/getty"
ln -sf ../bin/busybox "$ROOTFS/sbin/mdev"
ln -sf ../bin/busybox "$ROOTFS/sbin/reboot"
ln -sf ../bin/busybox "$ROOTFS/sbin/poweroff"

cat <<'EOF' > "$ROOTFS/etc/inittab"
::sysinit:/etc/init.d/rcS
ttyS0::respawn:/sbin/getty -n -l /bin/sh -L 115200 ttyS0 vt100
::ctrlaltdel:/sbin/reboot
::shutdown:/bin/umount -a -r
EOF

cat <<'EOF' > "$ROOTFS/etc/init.d/rcS"
#!/bin/sh
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
mkdir -p /dev/pts
mount -t devpts devpts /dev/pts
mount -t tmpfs tmpfs /run
echo /sbin/mdev > /proc/sys/kernel/hotplug
mdev -s
hostname minimal-busybox
EOF
chmod 0755 "$ROOTFS/etc/init.d/rcS"

# Pack as compressed cpio initramfs
(cd "$ROOTFS" && find . -print0 | cpio --null -ov --format=newc | gzip -9 > "$WORKDIR/initramfs.cpio.gz")

# Boot in QEMU with serial console attached to stdio
qemu-system-x86_64 \
  -kernel /boot/vmlinuz-"$(uname -r)" \
  -initrd "$WORKDIR/initramfs.cpio.gz" \
  -append "console=ttyS0 quiet" \
  -nographic -no-reboot
```

> [!TIP]
> Ensure the `busybox` binary used above is statically linked (`file "$(command -v busybox)"` reports `statically linked`). If it is dynamically linked, copy its ELF interpreter and `libc` shared libraries into `$ROOTFS/lib` or `$ROOTFS/lib64`, or the kernel will panic with `Attempted to kill init! exitcode=0x00007f00`.

## Limitations and Failure Modes

BusyBox `init` trades operational features for simplicity. Understanding its boundaries prevents hard-to-debug production outages:

- **No dependency graph or parallel startup**: `/etc/init.d/rcS` runs sequentially. A blocking network wait (such as `udhcpc` without a timeout) stalls the entire boot before `getty` spawns.
- **No process isolation or cgroup tracking**: Services started from `rcS` or `S[0-9][0-9]*` scripts inherit PID 1's environment unless explicitly wrapped. Double-forking daemons cannot be reliably supervised or cleanly killed as a process group.
- **Aggressive respawn without rate-limit backoff**: A misconfigured `respawn` entry restarts every 1 second forever, flooding serial consoles or logs. For supervised long-running services on minimal systems, pair BusyBox `init` with `runit` or `s6` as covered in [s6 and runit Minimalist Init](04-s6-and-runit-minimalist-init.md).
- **Silent failure on missing `/dev/console`**: If the kernel does not have `CONFIG_DEVTMPFS_MOUNT=y` and the rootfs image lacks a static `/dev/console` character node (`mknod -m 600 dev/console c 5 1`), `init` cannot open standard I/O and may exit or appear frozen with zero output. See [Troubleshooting: Init System Failures](07-troubleshooting-init-failures.md) for recovery procedures.
