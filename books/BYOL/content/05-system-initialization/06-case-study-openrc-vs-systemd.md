---
title: 'Case Study: Alpine’s OpenRC vs. Debian’s systemd'
---

# Case Study: Alpine’s OpenRC vs. Debian’s systemd

Alpine Linux and Debian represent two distinct engineering philosophies for user-space initialization. Alpine pairs BusyBox `init` (as PID 1) with OpenRC for dependency-ordered shell-based service management on top of musl libc. Debian uses `systemd` as PID 1, combining process supervision, cgroup v2 resource isolation, socket activation, device management (`udev`), and binary logging (`journald`) into an integrated suite on top of glibc.

![Architecture comparison of systemd, OpenRC, and s6 process trees, dependency resolution, and supervision models](../../images/diagram-init-systems-architecture.svg)

## PID 1 Architecture and Process Ownership

The most fundamental difference between the two distributions is what PID 1 actually does once the kernel hands off control from the initramfs.

### Alpine Linux: Split PID 1 and Service Manager

In Alpine, `/sbin/init` is BusyBox `init`. PID 1 does **not** parse service files, manage cgroups, or track daemons. Its responsibilities are strictly minimal:

1. Read `/etc/inittab` and execute `/sbin/openrc sysinit`, `/sbin/openrc boot`, and `/sbin/openrc default` in sequence.
2. Spawn and respawn virtual/serial terminal `getty` processes.
3. Reap orphaned zombie processes and handle shutdown signals (`SIGUSR1`, `SIGUSR2`, `SIGTERM`).

Once `/sbin/openrc default` finishes starting the configured services, the `openrc` binary exits. No OpenRC daemon remains resident unless individual services opt into `supervise-daemon`.

### Debian: Monolithic Resident PID 1

In Debian, `/sbin/init` is a symlink to `/lib/systemd/systemd`. PID 1 remains permanently resident as the control plane for the entire userspace:

- **Unified cgroup v2 ownership**: systemd mounts `/sys/fs/cgroup` and places every service into its own `.service` cgroup inside `system.slice`. Even if a daemon double-forks, the kernel's cgroup membership guarantees systemd tracks every descendant PID and can terminate the entire tree atomically.
- **Socket and D-Bus activation**: systemd binds listening sockets (e.g., `/run/systemd/journal/socket`, SSH sockets, or D-Bus) before the backing daemon starts, buffering incoming connections in the kernel until the service is ready.
- **Integrated core daemons**: `systemd-udevd` (hardware events), `systemd-journald` (structured logging), `systemd-logind` (user sessions and seats), and `systemd-resolved` / `systemd-networkd` (optional networking) communicate with PID 1 over private Unix sockets and D-Bus.

| Dimension | Alpine (BusyBox + OpenRC) | Debian (systemd) |
| :--- | :--- | :--- |
| **PID 1 binary** | `/bin/busybox` (symlinked as `/sbin/init`) | `/lib/systemd/systemd` |
| **C library** | musl libc | glibc |
| **Service definition** | POSIX shell scripts in `/etc/init.d/` | Declarative INI units in `/usr/lib/systemd/system/` |
| **Process tracking** | PID files via `start-stop-daemon` (or `supervise-daemon`) | Kernel cgroup v2 hierarchy (`system.slice/*.service`) |
| **Parallelism** | Optional (`rc_parallel="YES"` in `/etc/rc.conf`) | Default; aggressive socket/dependency parallelization |
| **Logging** | `syslogd` / `rsyslog` or per-service log files | `systemd-journald` (binary ring/disk logs + optional syslog forward) |
| **Idle memory footprint** | ~2–4 MB RSS (BusyBox + `mdev`/syslog) | ~15–30 MB RSS (`systemd` + `journald` + `udevd`) |
| **Desktop seat management** | `elogind` (extracted standalone logind) | `systemd-logind` |

## Dependency Resolution and State Management

OpenRC and systemd both compute a directed acyclic graph (DAG) of service dependencies, but they differ sharply in when and how that graph is evaluated.

### OpenRC Runlevels and `deptree`

OpenRC groups services into named runlevels (`sysinit`, `boot`, `default`, `shutdown`) represented by symlinks in `/etc/runlevels/<runlevel>/`. Every init script defines a `depend()` function declaring ordering and requirements (`need`, `use`, `want`, `before`, `after`, `provide`).

OpenRC caches the resolved graph in `/run/openrc/deptree` by sourcing `/etc/init.d/*` scripts whenever timestamps change. Runtime state is tracked via empty marker files in `/run/openrc/started/`, `/run/openrc/starting/`, and `/run/openrc/crashed/`. For a detailed breakdown of OpenRC's dependency keywords and `rc_parallel` behavior, see [OpenRC Dependency Management](03-openrc-dependency-management.md).

### systemd Units and Targets

Debian's systemd replaces runlevels with `.target` units (`sysinit.target`, `basic.target`, `multi-user.target`, `graphical.target`). Dependencies (`Requires=`, `Wants=`, `BindsTo=`) are decoupled from ordering (`After=`, `Before=`).

Because unit files are declarative INI files rather than executable shell scripts, systemd parses the entire unit graph in C without spawning subshells. This eliminates shell startup overhead and makes static validation (`systemd-analyze verify`) and critical-path profiling (`systemd-analyze critical-chain`) fast and deterministic. See [Deep Dive: systemd](02-deep-dive-systemd.md) for unit lifecycle internals.

## Side-by-Side Service Definition

Consider running a custom Go telemetry exporter (`/usr/local/bin/metrics-agent`) as an unprivileged user `metrics`, listening on port 9100, with automatic restart on failure and restricted filesystem access.

### Alpine OpenRC (`/etc/init.d/metrics-agent`)

Using OpenRC's `supervise-daemon` avoids fragile PID-file polling and provides automatic crash restarts:

```sh
#!/sbin/openrc-run

name="metrics-agent"
description="Host telemetry exporter"

command="/usr/local/bin/metrics-agent"
command_args="--listen=:9100"
command_user="metrics:metrics"
supervisor="supervise-daemon"
respawn_delay=5
respawn_max=10
output_log="/var/log/metrics-agent.log"
error_log="/var/log/metrics-agent.err"

depend() {
    need net
    after firewall
}
```

Enable and start the service on Alpine:

```bash
chmod 0755 /etc/init.d/metrics-agent
rc-update add metrics-agent default
rc-service metrics-agent start
rc-status
```

### Debian systemd (`/etc/systemd/system/metrics-agent.service`)

systemd expresses the same service declaratively and adds kernel-enforced sandboxing (namespaces, capabilities, seccomp) directly in the unit:

```ini
[Unit]
Description=Host telemetry exporter
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=metrics
Group=metrics
ExecStart=/usr/local/bin/metrics-agent --listen=:9100
Restart=on-failure
RestartSec=5s

# Kernel-enforced sandboxing
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
CapabilityBoundingSet=
MemoryMax=128M

[Install]
WantedBy=multi-user.target
```

Enable, start, and inspect the service on Debian:

```bash
systemctl daemon-reload
systemctl enable --now metrics-agent.service
systemctl status metrics-agent.service
journalctl -u metrics-agent.service -n 50 --no-pager
```

> [!IMPORTANT]
> In OpenRC, `supervise-daemon` provides process supervision and basic respawn limits, whereas `start-stop-daemon` (the historical default) does not restart crashed processes. Neither provides cgroup memory limits or mount-namespace sandboxing without external wrappers like `cgroups` scripts or `bwrap`.

## Operational Trade-Offs and Failure Modes

Choosing between an OpenRC-style split architecture and systemd depends on target constraints:

- **Container and minimal VM footprints**: Alpine's BusyBox + OpenRC stack boots in tens of milliseconds when needed and adds negligible RAM overhead, making it well suited to resource-constrained appliances, edge nodes, and custom embedded builds.
- **Fleet standardization and security hardening**: Debian's systemd provides uniform unit semantics, per-service cgroup v2 resource caps, structured journald metadata (`_SYSTEMD_UNIT`, `_PID`, `_UID`), and declarative sandboxing across thousands of packages without requiring each maintainer to write custom shell boilerplate.

### Characteristic Failure Modes

| Failure Scenario | Alpine (OpenRC) Behavior | Debian (systemd) Behavior |
| :--- | :--- | :--- |
| **Daemon crashes silently** | With `start-stop-daemon`, service remains marked `started` until checked; `rc-status` reports `crashed` only after status probe. Requires `rc-service <svc> zap` to clear stale state. | cgroup empties immediately; systemd marks unit `failed`, logs exit status/signal to `journald`, and applies `Restart=` policy. |
| **PID file corruption / reuse** | `start-stop-daemon` may signal an unrelated process if a stale PID file matches a newly recycled PID (unless `--exec` matches). | Immune to PID reuse; `SIGTERM`/`SIGKILL` targets every PID in the unit's cgroup. |
| **Dependency ordering cycle** | `rc` detects loop during `deptree` generation and drops or warns on the cyclic edge; boot continues with degraded ordering. | systemd logs `Found ordering cycle on ...` and deletes one job from the transaction to break the cycle, potentially skipping a critical mount or service. |
| **Slow storage / network mount** | Blocks sequential boot until mount or DHCP command times out; easy to inspect by reading `/etc/init.d/` shell scripts. | `A start job is running for ...` blocks target completion for `DefaultTimeoutStartSec` (90s) unless `nofail` or `x-systemd.device-timeout=` is set. |
| **Broken shell syntax in service** | A typo or unquoted variable in `/etc/init.d/<svc>` can abort service startup or fail silently if `set -e` is omitted. | `systemd-analyze verify` catches invalid unit keys and missing binaries before reload. |

> [!TIP]
> When building a custom distribution from scratch, start with BusyBox or OpenRC if your primary goal is understanding every line executed during boot. Adopt systemd (or a dedicated supervisor like `s6`) when you need guaranteed process-tree containment, cgroup resource accounting, and declarative service sandboxing.
