---
title: User Permissions, Capabilities, Namespaces, cgroups
---

# User Permissions, Capabilities, Namespaces, cgroups

Linux process isolation is built from four orthogonal kernel mechanisms: Discretionary Access Control (DAC) determines *who* a process runs as, capabilities slice root's monolithic privilege into discrete checks, namespaces virtualize *what* global resources a process can see, and control groups (cgroups v2) bound *how much* hardware a process tree can consume. Every modern container runtime, systemd service sandbox, and unprivileged package builder composes these four primitives together.

## Discretionary Access Control (DAC)

Every Linux process carries four user IDs (`ruid`, `euid`, `suid`, `fsuid`) and four group IDs (`rgid`, `egid`, `sgid`, `fsgid`), plus a list of supplementary groups. Kernel permission checks on files and IPC objects compare the process's **effective** ID (`euid`/`egid`)—and for filesystem operations specifically, `fsuid`/`fsgid`—against the inode's owner, group, and mode bits.

```bash
# Inspect real, effective, saved, and filesystem UIDs/GIDs of the current shell
grep -E '^(Uid|Gid|Groups):' /proc/$$/status
```

### Special Mode Bits and ACLs

Beyond standard `rwx` (`0777`) bits, three special mode bits (`07000`) alter execution and directory semantics:

- **SetUID (`4000`, `u+s`)**: Executing a binary sets the process's `euid` and `suid` to the file's owner (typically `0`, `root`). Any bug in a SetUID-root binary grants full system compromise.
- **SetGID (`2000`, `g+s`)**: On an executable, sets `egid` to the file's group. On a directory, newly created files inherit the directory's group instead of the creator's primary group.
- **Sticky bit (`1000`, `o+t`)**: On a directory such as `/tmp`, prevents users from unlinking or renaming files they do not own, even when the directory is world-writable (`1777`).

When user/group/other triplets are too coarse—such as granting `systemd-journal` or a build user read-only access to a log directory—POSIX Access Control Lists (ACLs) attach per-user and per-group entries via extended attributes (`system.posix_acl_access`).

```bash
# Grant user 'builder' read+execute on /var/cache/pkg without changing ownership
setfacl -m u:builder:rx /var/cache/pkg
getfacl /var/cache/pkg
```

> [!IMPORTANT]
> In modern distributions, avoid creating new SetUID-root binaries. Replace SetUID helpers with `systemd` services over D-Bus/polkit, socket-activated daemons, or narrow file capabilities. SetUID bits are also ignored completely on filesystems mounted with `nosuid`.

## Linux Capabilities

Historically, UID `0` bypassed all kernel permission checks. Linux capabilities partition that superuser power into 41 distinct privileges (as of Linux 6.x), defined in `<linux/capability.h>`.

| Capability | Privilege Granted | Risk Profile |
| :--- | :--- | :--- |
| `CAP_NET_BIND_SERVICE` | Bind TCP/UDP ports below `1024` | Low; easily replaced by `net.ipv4.ip_unprivileged_port_start=0` |
| `CAP_NET_RAW` | Open raw/packet sockets (`ping`, `tcpdump`) | Medium; enables packet spoofing on shared networks |
| `CAP_DAC_OVERRIDE` | Bypass file read/write/execute DAC checks | High; can read `/etc/shadow` or overwrite binaries |
| `CAP_BPF` + `CAP_PERFMON` | Load eBPF programs and attach perf events | High; kernel-space observability/networking |
| `CAP_SYS_ADMIN` | Mount filesystems, namespaces, `swapon`, `ioctl`s | Critical; effectively equivalent to full `root` |

### The Five Capability Sets

Every thread maintains five capability bitmasks, observable in `/proc/<pid>/status`:

1. **Permitted (`CapPrm`)**: The superset of capabilities a thread may activate.
2. **Effective (`CapEff`)**: The capabilities the kernel actively checks right now.
3. **Inheritable (`CapInh`)**: Capabilities preserved across `execve()` when combined with file inheritable bits.
4. **Bounding (`CapBnd`)**: A permanent ceiling; once a bit is dropped from `CapBnd`, neither the process nor its children can ever regain it, even by executing a SetUID-root binary.
5. **Ambient (`CapAmb`)**: Capabilities automatically raised into `CapPrm` and `CapEff` across `execve()` of normal, non-SetUID binaries (requires the bit to be present in both `CapPrm` and `CapInh`).

### Granting and Inspecting Capabilities

```bash
# Allow an unprivileged binary to bind port 80/443 without running as root
sudo setcap 'cap_net_bind_service=+ep' /usr/local/bin/caddy
getcap /usr/local/bin/caddy

# Decode capability hex bitmasks of any running process
grep Cap /proc/self/status
capsh --decode=0000000000000400
```

> [!WARNING]
> Setting `NoNewPrivs=1` (via `prctl(PR_SET_NO_NEW_PRIVS, 1)` or `NoNewPrivileges=yes` in systemd) permanently prevents `execve()` from granting *any* new privileges via SetUID, SetGID, or file capabilities (`setcap`). Systemd sandboxes enable this alongside `CapabilityBoundingSet=` to guarantee a compromised worker cannot escalate via SetUID helpers on disk.

## Kernel Namespaces

Namespaces wrap global kernel resources so processes inside a namespace see an isolated instance. Linux provides eight namespace types:

| Flag | Namespace | Resource Isolated |
| :--- | :--- | :--- |
| `CLONE_NEWNS` | Mount (`mnt`) | Filesystem mount table and propagation |
| `CLONE_NEWPID` | PID (`pid`) | Process ID tree (first process becomes PID 1) |
| `CLONE_NEWNET` | Network (`net`) | Interfaces, routing tables, `nftables`, sockets |
| `CLONE_NEWIPC` | IPC (`ipc`) | SysV IPC and POSIX message queues |
| `CLONE_NEWUTS` | UTS (`uts`) | Hostname and NIS domain name |
| `CLONE_NEWUSER` | User (`user`) | UID/GID mappings and capability sets |
| `CLONE_NEWCGROUP` | Cgroup (`cgroup`) | Cgroup root directory view (`/proc/self/cgroup`) |
| `CLONE_NEWTIME` | Time (`time`) | `CLOCK_MONOTONIC` and `CLOCK_BOOTTIME` offsets |

### Runnable Example: Unprivileged Rootless Container

Combining `--user` with `--map-root-user`, `--pid`, `--mount-proc`, and `--net` creates an isolated environment as an unprivileged user without `sudo`:

```bash
# Enter a new user, PID, mount, UTS, and network namespace as unprivileged user
unshare --user --map-root-user --pid --fork --mount-proc --uts --net /bin/bash -c '
  hostname isolated-build
  ip link set lo up
  ps -ef
  grep Uid /proc/self/status
'
```

Inside that shell, `whoami` reports `root` and `ps -ef` shows only PID 1 (`bash`) and `ps`. Outside on the host, the kernel still tracks the process under the original unprivileged UID via `/proc/<pid>/uid_map`:

```bash
# View UID mapping of a process inside a user namespace
cat /proc/$$/uid_map
# Format: <inside-uid> <outside-uid> <range-length>
```

> [!NOTE]
> Unprivileged user namespaces expose large kernel attack surfaces (such as `nf_tables` and filesystem drivers) to non-root users with `CAP_SYS_ADMIN` *inside* the namespace. Several distributions restrict unprivileged user namespaces by default—either via `sysctl kernel.unprivileged_userns_clone=0` or via AppArmor userns profiles (`kernel.apparmor_restrict_unprivileged_userns=1`) that require an explicit AppArmor profile for tools like `bwrap` or `podman`.

## Control Groups v2 (cgroups v2)

While namespaces control visibility, cgroups v2 control resource allocation and accounting. Unlike legacy cgroups v1—which maintained separate directory trees per controller (`cpu`, `memory`, `blkio`) and caused synchronization bugs—cgroups v2 uses a single unified hierarchy mounted at `/sys/fs/cgroup`.

```bash
# Confirm unified cgroups v2 is active (type should be cgroup2fs)
stat -fc %T /sys/fs/cgroup

# List controllers available at the root
cat /sys/fs/cgroup/cgroup.controllers
```

### Live Resource Limits with `systemd-run`

In a systemd-based distribution, PID 1 owns `/sys/fs/cgroup` and delegates subtrees safely. Never `mkdir` directly under `/sys/fs/cgroup` on a systemd host; use `systemd-run` to create transient scopes or services with hard resource bounds.

```bash
# Run a memory- and PID-bounded build command as an unprivileged user
systemd-run --user --scope \
  -p MemoryHigh=512M \
  -p MemoryMax=768M \
  -p TasksMax=128 \
  -p CPUQuota=150% \
  bash -c 'cat /proc/self/cgroup; sleep 2'
```

Key cgroups v2 controls for production reliability:

- **`memory.high` vs. `memory.max`**: `memory.high` throttles the cgroup and triggers aggressive page reclaim when exceeded, generating Pressure Stall Information (`memory.pressure`) for `systemd-oomd`. `memory.max` is a hard ceiling that invokes the kernel OOM killer inside that cgroup alone, protecting the rest of the host.
- **`pids.max` (`TasksMax=`)**: Bounds the total number of threads/processes in the cgroup, neutralizing fork bombs before they exhaust the host PID table.
- **`io.max` / `io.weight`**: Prevents background package builds or log compaction from starving interactive desktop or database I/O.

## Common Failure Modes and Debugging

| Failure Symptom | Underlying Cause | Diagnostic Command |
| :--- | :--- | :--- |
| `EPERM` even when running as UID `0` | Process is inside a restricted `CapBnd` (container or systemd unit) or `user` namespace | `grep -E 'CapBnd\|CapEff\|NoNewPrivs' /proc/<pid>/status` |
| Ambient capability lost after `execve()` | Binary is dynamically linked and `LD_LIBRARY_PATH` / secure-exec cleared it, or bit missing from `CapInh` | `getpcaps <pid>` and verify `CapInh` matches `CapAmb` |
| `unshare: write failed /proc/self/uid_map: Operation not permitted` | Writing multi-UID map without `newuidmap` (`/etc/subuid`) or kernel restricts unprivileged userns | `sysctl kernel.unprivileged_userns_clone kernel.apparmor_restrict_unprivileged_userns` |
| `mount` fails inside `systemd` service with `EROFS` or `EPERM` | `ProtectSystem=strict`, `PrivateDevices=yes`, or `SystemCallFilter` active on the unit | `systemd-analyze security <unit>` and `systemctl show <unit> -p CapabilityBoundingSet` |
| Container runtime fails with `cgroup v1` error | Kernel booted with `systemd.unified_cgroup_hierarchy=0` or missing `CONFIG_CGROUPS` controllers | `mount \| grep cgroup` and `cat /sys/fs/cgroup/cgroup.controllers` |
