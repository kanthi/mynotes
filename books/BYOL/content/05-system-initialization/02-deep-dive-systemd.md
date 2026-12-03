---
title: 'Deep Dive: systemd Targets, Units, and Dependencies'
---

# Deep Dive: systemd Targets, Units, and Dependencies

`systemd` models the entire operating system state as a directed graph of typed **units** backed by Linux `cgroups v2` for process containment. Rather than running sequential shell scripts, `systemd` computes a transaction from the requested target, resolves requirement and ordering edges independently, and executes as many independent units in parallel as the kernel and hardware allow.

## The Unit Graph and cgroups v2 Architecture

Unlike legacy init systems that rely on PID files, `systemd` places every started service into its own unified control group (`cgroup v2`) path under `/sys/fs/cgroup/system.slice/<unit>.service`. Because cgroup membership is inherited across `fork()` and `clone()` and cannot be escaped by unprivileged processes, `systemd` always knows every process belonging to a service—even if the daemon spawns worker pools or double-forks.

![Architecture comparison of systemd unit graphs, OpenRC dependency-ordered scripts, and s6 supervision trees](../../images/diagram-init-systems-architecture.svg)

Inspect the live cgroup hierarchy and resource consumption on a running system:

```bash
# Display the cgroup tree with PIDs grouped by slice and unit
systemd-cgls

# Monitor real-time CPU, memory, and I/O usage per unit
systemd-cgtop
```

## Core Unit Types and Directory Precedence

Every managed resource—whether a daemon, a mount point, a socket, or a synchronization milestone—is represented by a unit file whose suffix defines its type.

| Unit Suffix | Purpose | Typical Example |
| :--- | :--- | :--- |
| `.service` | Managed background daemon or oneshot command | `sshd.service`, `systemd-journald.service` |
| `.target` | Synchronization point grouping other units (replaces runlevels) | `multi-user.target`, `network-online.target` |
| `.socket` | Listening network, Unix, or FIFO socket for on-demand activation | `docker.socket`, `dbus.socket` |
| `.mount` | Filesystem mount point (often generated from `/etc/fstab`) | `boot-efi.mount`, `tmp.mount` |
| `.automount` | Lazy mount point triggered on first directory access | `proc-sys-fs-binfmt_misc.automount` |
| `.timer` | Calendar or monotonic schedule triggering a matching `.service` | `logrotate.timer`, `fstrim.timer` |
| `.path` | Inotify filesystem watcher triggering a `.service` on file changes | `cups.path` |
| `.slice` | Cgroup hierarchy node for aggregate CPU/memory/I/O limits | `system.slice`, `user.slice` |
| `.scope` | Externally created process group (such as user login sessions or containers) | `session-1.scope` |

`systemd` loads unit files from three directories in strict precedence order (highest to lowest):

1. `/etc/systemd/system/` — Local administrator overrides and custom units.
2. `/run/systemd/system/` — Ephemeral runtime units generated at boot (such as `systemd-fstab-generator`).
3. `/usr/lib/systemd/system/` — Vendor and distribution-packaged units.

> [!TIP]
> Never edit files in `/usr/lib/systemd/system/` directly; package upgrades overwrite them. Instead, use `systemctl edit <unit>` to create a drop-in override in `/etc/systemd/system/<unit>.d/override.conf`, and inspect the merged effective configuration with `systemctl cat <unit>`.

When overriding a list-valued directive (such as `ExecStart=` or `ReadWritePaths=`) in a drop-in file, assign an empty value first to clear the vendor setting before specifying the new value:

```ini
# /etc/systemd/system/nginx.service.d/override.conf
[Service]
ExecStart=
ExecStart=/usr/sbin/nginx -g "daemon off; error_log stderr;"
```

## Dependency Semantics vs. Ordering Semantics

The single most common mistake when authoring `systemd` units is conflating **requirement** (what must start) with **ordering** (when it must start). In `systemd`, these two concepts are completely orthogonal.

### Requirement Dependencies

Requirement directives in the `[Unit]` section define activation and failure propagation edges:

- `Wants=`: Weak requirement. Starting this unit enqueues the listed units, but if they fail to start, this unit continues starting anyway. Preferred for most loose couplings.
- `Requires=`: Strong requirement. If a listed unit fails to start or is explicitly stopped, this unit is not started (or is stopped as well).
- `Requisite=`: Strict check without activation. If the listed unit is not *already* active, this unit fails immediately without attempting to start the dependency.
- `BindsTo=`: Tight lifecycle binding. Behaves like `Requires=`, but also stops this unit if the target unit unexpectedly crashes or vanishes (common for hardware `.device` units).
- `PartOf=`: One-way stop/restart propagation. Stopping or restarting the parent unit (typically a `.target`) also stops or restarts this unit.
- `Conflicts=`: Mutual exclusion. Starting this unit immediately stops the listed unit.
- `Upholds=` / `UpheldBy=`: Continuous supervision dependency (added in systemd 250+). As long as the parent unit is active, `systemd` continuously restarts any upheld unit that exits, even if its own `Restart=` is `no`.

### Ordering Dependencies

Ordering directives (`Before=` and `After=`) control *only* execution sequence when both units appear in the same transaction; they never pull in or start another unit on their own.

If `app.service` declares `Requires=postgresql.service` **without** `After=postgresql.service`, `systemd` starts both units simultaneously in parallel.

```ini
[Unit]
Description=Application API Server
Requires=postgresql.service
After=postgresql.service network-online.target
Wants=network-online.target
```

Unless `DefaultDependencies=no` is set in `[Unit]`, `systemd` automatically injects implicit `Requires=sysinit.target`, `After=sysinit.target basic.target`, and `Conflicts=shutdown.target` `Before=shutdown.target` into standard `.service` units. Early-boot services that run *before* local filesystems or `sysinit.target` (such as storage or encryption daemons) must explicitly set `DefaultDependencies=no` to avoid dependency cycles.

## Targets and Boot Synchronization Points

Targets act as directed synchronization barriers during boot:

```text
local-fs.target ──> sysinit.target ──> basic.target ──> multi-user.target ──> graphical.target
                         │                                    ▲
                         └──> network-pre.target              │
                                   │                          │
                                   └──> network.target ───────┘
                                             │
                                             └──> network-online.target
```

- `local-fs.target`: All local filesystems in `/etc/fstab` are mounted.
- `sysinit.target`: Early system initialization (`udev`, `tmpfiles`, swap, random seed, `sysctl`) is complete.
- `basic.target`: Socket units, timers, and path units are active; regular services may now start.
- `network.target`: Only indicates that the network management stack has started—**not** that an IP address or default route is configured.
- `network-online.target`: Blocks until a network manager (`systemd-networkd-wait-online` or `NetworkManager-wait-online`) confirms routable connectivity. Only use this for services that truly cannot bind to wildcard addresses (`0.0.0.0` / `::`) or retry DNS/connections.
- `multi-user.target`: Standard non-graphical server target (analogous to SysV runlevel 3).
- `graphical.target`: Multi-user target plus display manager (analogous to SysV runlevel 5).

Profile boot latency and locate slow synchronization barriers with `systemd-analyze`:

```bash
# Show total kernel, initramfs, and userspace boot time
systemd-analyze time

# Print the critical chain of time-blocking units to reach default.target
systemd-analyze critical-chain

# Inspect the top 15 slowest units
systemd-analyze blame | head -n 15
```

## Production Service Hardening and Readiness

Modern `systemd` services run in the foreground, report readiness explicitly, and execute inside tight kernel sandboxes.

### Readiness Protocols: Type=notify and notify-reload

Legacy `Type=forking` forces `systemd` to guess readiness by waiting for the parent process to exit and reading a `PIDFile=`. Modern daemons should use `Type=notify` (or `Type=notify-reload` in systemd 253+, which replaces synchronous `ExecReload=` scripts with `sd_notify("RELOADING=1")` followed by `READY=1`).

With `Type=notify`, `systemd` passes `NOTIFY_SOCKET` in the environment. Dependent units ordered `After=` this service remain blocked until the daemon sends `READY=1`. Combining this with `WatchdogSec=` enables active liveness probing: if the daemon deadlocks and stops sending `WATCHDOG=1` within half the watchdog interval, `systemd` kills and restarts it automatically.

### Socket Activation and Dynamic Sandboxing

Socket activation decouples service startup from client startup. `systemd` creates the listening socket from the `.socket` unit and passes file descriptor `3` (`SD_LISTEN_FDS_START`) to the `.service` on the first incoming connection.

```ini
# /etc/systemd/system/metrics-proxy.socket
[Unit]
Description=Metrics Proxy Listening Socket

[Socket]
ListenStream=127.0.0.1:9105
NoDelay=true

[Install]
WantedBy=sockets.target
```

```ini
# /etc/systemd/system/metrics-proxy.service
[Unit]
Description=Metrics Proxy Daemon
Requires=metrics-proxy.socket
After=metrics-proxy.socket

[Service]
Type=notify
ExecStart=/usr/local/bin/metrics-proxy --systemd-socket
Restart=on-failure
RestartSec=2s
WatchdogSec=30s

# Sandboxing and privilege reduction
DynamicUser=yes
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
CapabilityBoundingSet=
SystemCallFilter=@system-service
SystemCallErrorNumber=EPERM

[Install]
WantedBy=multi-user.target
```

`DynamicUser=yes` allocates a transient UID/GID for the service's lifetime without touching `/etc/passwd`, and implies `ProtectSystem=strict` (mounting the entire filesystem hierarchy read-only except `/dev`, `/proc`, `/sys`, and explicit `StateDirectory=`/`RuntimeDirectory=` paths).

Audit the security exposure score of all running services after applying sandboxing directives:

```bash
# Score all services from 0.0 (SAFE) to 10.0 (UNSAFE)
systemd-analyze security

# Inspect individual sandbox directives for a specific unit
systemd-analyze security metrics-proxy.service
```

## Failure Modes in Unit Graphs

1. **Ordering cycles**: When unit `A` has `Before=B` and `B` has `Before=A` (often indirectly through `basic.target`), `systemd` logs `Ordering cycle found, skipping ...` and **arbitrarily deletes one ordering edge** to break the cycle. Always inspect `journalctl -b -p err` for cycle warnings; an arbitrary broken edge can silently start a firewall or filesystem check *after* the services it was meant to protect.
2. **Start-limit lockout**: By default, if a service restarts more than 5 times within 10 seconds (`StartLimitBurst=5`, `StartLimitIntervalSec=10s`), `systemd` marks it `failed` with `start-limit-hit` and stops retrying. When deploying services that depend on external databases or transient mounts, configure `RestartSec=5s` so the burst window is not exhausted in milliseconds.
3. **`BindsTo=` cascade stops**: Binding a database or application service with `BindsTo=` to a virtual network or mount unit that flaps during live reconfiguration will immediately terminate the application. Reserve `BindsTo=` for hard dependencies and use `Wants=` or `Requires=` otherwise.
4. **Blocking `multi-user.target` on `network-online.target`**: Pulling `network-online.target` into `WantedBy=multi-user.target` without a service that genuinely needs it delays every SSH and login prompt by 30–120 seconds whenever a secondary NIC has no cable plugged in.
