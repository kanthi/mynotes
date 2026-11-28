---
title: 'Case Study: Alpine’s OpenRC vs. Debian’s systemd'
---

# Case Study: Alpine’s OpenRC vs. Debian’s systemd

The choice of init system represents a major fork in distribution philosophy. Comparing Debian's adoption of `systemd` with Alpine's retention of `OpenRC` illustrates the trade-offs between a tightly integrated system platform and a composable set of POSIX utilities.

| Architectural Dimension | Debian (`systemd`) | Alpine (`OpenRC`) |
| :--- | :--- | :--- |
| **Philosophy** | Integrated unified system platform | Composable POSIX shell + C tools |
| **Codebase Footprint** | > 1.2 million lines of C | ~50,000 lines of C + POSIX shell |
| **Process Tracking** | Kernel cgroups v2 (`system.slice`) | PID files, `start-stop-daemon`, or `supervise-daemon` |
| **Logging Mechanism** | Binary structured `journald` | Plaintext logs (`syslog`, `rsyslog`, or `s6-log`) |
| **Socket Activation** | Built-in via `.socket` units | External superservers (`inetd`) or daemon-native |
| **Idle Resident RAM** | ~30–40 MB (`systemd` + `journald` + `udevd`) | < 3 MB (`busybox init` + `openrc`) |
| **Desktop Integration** | Native (`systemd-logind`, D-Bus, GNOME/KDE) | Requires shims (`elogind` or `seatd`) |

![Linux init systems architecture comparing systemd, OpenRC, and s6](../../images/diagram-init-systems-architecture.svg)

## Debian: The Integrated Platform

Debian adopted `systemd` as its default init system in Debian 8 (Jessie) because modern desktop environments, container hosts, and enterprise workloads benefit from kernel-enforced boundaries and uniform introspection:

- **`systemd-logind`:** Dynamically manages user seats, virtual terminal switching, and device node ACLs (`uaccess` udev tags) so unprivileged desktop users can open `/dev/dri/card0` or audio devices without adding every user to static `video` and `audio` groups.
- **Structured Journaling (`journald`):** Captures stdout/stderr, kernel `kmsg`, and syslog in an indexed binary journal tagged with `_PID`, `_UID`, `_SYSTEMD_UNIT`, and `_SYSTEMD_CGROUP`. Unprivileged services cannot spoof another unit's metadata.
- **Declarative Sandboxing:** Unit directives such as `ProtectSystem=strict`, `PrivateTmp=yes`, `NoNewPrivileges=yes`, and `MemoryMax=256M` configure Linux namespaces, seccomp-bpf filters, and cgroup v2 resource limits directly in the service definition.

## Alpine: The Lean Container & Appliance Champion

Alpine retained `OpenRC` (paired with BusyBox `init` as PID 1) because its primary targets are musl-based containers, embedded appliances, and network routers:

- **Minimal Attack Surface & Footprint:** A container base image running a single microservice rarely needs D-Bus, dynamic seat management, or udev hardware rulesets. OpenRC adds almost zero memory or binary overhead.
- **Zero `glibc` Dependency:** OpenRC compiles cleanly against `musl-libc` using standard POSIX shell (`/bin/sh`), whereas `systemd` historically relies on `glibc`-specific extensions (`nsswitch`, `glob`, `printf` specifiers) and requires heavy patching to run on `musl`.
- **Transparent Execution:** An administrator can open `/etc/init.d/chronyd` and read the exact shell hooks, command flags, and pre-start checks without tracing C source code.

## Side-by-Side Service Comparison: `byol-api`

Consider how a distribution packages the exact same HTTP API daemon (`/usr/bin/byol-api`) under both init systems—including unprivileged execution, crash recovery, and resource bounds.

### Debian `systemd` Unit + Socket Activation

```ini
# /etc/systemd/system/byol-api.socket
[Unit]
Description=BYOL API Listening Socket

[Socket]
ListenStream=127.0.0.1:8080
NoDelay=true

[Install]
WantedBy=sockets.target
```

```ini
# /etc/systemd/system/byol-api.service
[Unit]
Description=BYOL Local API Service
Requires=byol-api.socket
After=network-online.target
Wants=network-online.target

[Service]
Type=notify
ExecStart=/usr/bin/byol-api --listen-fd
ExecReload=/bin/kill -HUP $MAINPID
Restart=on-failure
RestartSec=3s

# Kernel-enforced cgroup & namespace hardening
DynamicUser=yes
StateDirectory=byol-api
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
NoNewPrivileges=yes
CapabilityBoundingSet=
MemoryMax=256M
CPUQuota=50%

[Install]
WantedBy=multi-user.target
```

Notice two capabilities unique to `systemd`: `byol-api.socket` binds `127.0.0.1:8080` *before* the daemon starts, queuing incoming TCP connections in the kernel, and `DynamicUser=yes` allocates a transient UID/GID without modifying `/etc/passwd`.

### Alpine `OpenRC` Service Script + Configuration

In OpenRC, configuration parameters live separately in `/etc/conf.d/byol-api` so package upgrades can replace `/etc/init.d/byol-api` cleanly while preserving admin tuning:

```bash
# /etc/conf.d/byol-api
BYOL_API_OPTS="--listen 127.0.0.1:8080 --workers 2"
BYOL_API_USER="byol:byol"
```

```bash
#!/sbin/openrc-run
# /etc/init.d/byol-api

name="byol-api"
description="BYOL Local API Service"
command="/usr/bin/byol-api"
command_args="${BYOL_API_OPTS}"
command_user="${BYOL_API_USER:-byol:byol}"
command_background="yes"
pidfile="/run/${RC_SVCNAME}.pid"

# Use OpenRC's built-in process supervisor for crash restarts
supervisor="supervise-daemon"
respawn_delay=3
respawn_max=5

output_log="/var/log/${RC_SVCNAME}.log"
error_log="/var/log/${RC_SVCNAME}.err"

depend() {
    need net
    use logger
    after firewall
}

start_pre() {
    checkpath --directory --owner "${command_user}" --mode 0750 /var/lib/byol-api
}
```

> [!NOTE]
> Classic OpenRC scripts used `start-stop-daemon` without automatic restarts; modern OpenRC adds `supervisor="supervise-daemon"`, which keeps a lightweight C supervisor attached to restart crashed daemons without relying on PID files alone.

## Operational & Debugging Drills

When a service fails to start during boot or a daemon silently exits, each init system exposes a distinct set of diagnostic commands.

### Inspecting Boot Ordering and Dependency Graphs

```bash
# --- Debian / systemd ---
# 1. Measure total boot latency and inspect the critical startup chain
systemd-analyze time
systemd-analyze critical-chain byol-api.service

# 2. Print all reverse and forward dependencies of a unit
systemctl list-dependencies byol-api.service --all

# 3. Audit the security sandboxing exposure of every running service
systemd-analyze security byol-api.service
```

```bash
# --- Alpine / OpenRC ---
# 1. Show all runlevels and current service states (started, stopped, crashed)
rc-status -a

# 2. Print the resolved dependency cache and verify why a service is ordered
rc-status --servicelist
cat /run/openrc/deptree | grep -A 6 'byol-api'

# 3. Trace every shell line executed during service startup
rc-service --debug byol-api start
```

### Process Trees, Resource Accounting, and Crash Triage

```bash
# --- Debian / systemd ---
# View the cgroup hierarchy and live memory/CPU consumption per service
systemd-cgls /system.slice/byol-api.service
systemd-cgtop -n 1

# Stream structured logs for only this service since last boot
journalctl -u byol-api.service -b -n 50 --no-pager

# Check exact exit status, cgroup OOM kills, and effective directives
systemctl show byol-api.service -p ActiveState -p SubState -p ExecMainStatus -p MemoryCurrent
```

```bash
# --- Alpine / OpenRC ---
# Inspect the running process tree under supervise-daemon
pgrep -af byol-api
pstree -p "$(cat /run/byol-api.pid)" 2>/dev/null || ps -ef | grep '[b]yol-api'

# Check crashed services (started by OpenRC, but process disappeared)
rc-status --crashed

# Inspect plaintext logs and reset a crashed service state before retrying
tail -n 50 /var/log/byol-api.err
rc-service byol-api zap
rc-service byol-api start
```

> [!TIP]
> On OpenRC, if a daemon dies outside OpenRC's knowledge (for instance via `kill -9`), `rc-status` marks it `crashed` and refuses to `start` until you clear the stale state directory under `/run/openrc/started/` using `rc-service <name> zap`.

## Decision Matrix for BYOL Builders

| Target Distribution Profile | Recommended Init | Key Rationale |
| :--- | :--- | :--- |
| **Desktop Workstation (GNOME, KDE, Sway + portals)** | `systemd` (or `OpenRC` + `seatd` for Sway) | GNOME and KDE depend directly on `logind` and user D-Bus units; `seatd` covers wlroots compositors cleanly |
| **Enterprise Server / Kubernetes Host** | `systemd` | `cgroups v2` delegation, `journald` audit trails, `.timer` units, and `systemd-networkd` |
| **Ultra-lean musl Container / Appliance (< 20 MB)** | `OpenRC` or `s6` / BusyBox `init` | Compiles natively on `musl`, zero D-Bus/udev requirement, minimal memory overhead |
| **Embedded Router / Rescue Live Environment** | BusyBox `init` + `OpenRC` | Single static BusyBox binary + readable shell scripts easy to inspect in an emergency shell |
