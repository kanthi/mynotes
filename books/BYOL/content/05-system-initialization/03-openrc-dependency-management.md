---
title: 'OpenRC: Dependency-Based Service Management'
---

# OpenRC: Dependency-Based Service Management

OpenRC is a dependency-based service manager written in portable C and POSIX shell. Unlike `systemd` or `runit`, OpenRC does not replace `/sbin/init`—it works alongside an existing PID 1 (typically SysVinit on Gentoo or BusyBox `init` on Alpine Linux) to compute a service dependency graph, start independent services in parallel, and manage runlevels cleanly.

## Architecture: Separation of Init and Service Supervision

In an OpenRC distribution, `/sbin/init` remains minimal: its only job is to read `/etc/inittab`, invoke `/sbin/openrc` for each boot stage, spawn `getty` login prompts, and reap zombie processes.

A typical OpenRC `/etc/inittab` delegates system initialization, runlevel transitions, and shutdown directly to `/sbin/openrc`:

```text
::sysinit:/sbin/openrc sysinit
::wait:/sbin/openrc boot
::wait:/sbin/openrc default

tty1::respawn:/sbin/getty 38400 tty1

::ctrlaltdel:/sbin/reboot
::shutdown:/sbin/openrc shutdown
```

OpenRC organizes services into five standard runlevels:

- `sysinit`: Mounts virtual filesystems (`/proc`, `/sys`, `/dev`), starts `udev`/`mdev`, and initializes early hardware.
- `boot`: Checks and mounts local filesystems, sets hostname, configures loopback networking, and starts system logging.
- `default`: Normal multi-user operational state (network interfaces, SSH, application daemons).
- `nonetwork`: Optional fallback runlevel without network services.
- `shutdown`: Tears down services in reverse dependency order, unmounts filesystems, and syncs disks.

## Anatomy of an OpenRC Service Script

Service definitions live in `/etc/init.d/<service>` and use `#!/sbin/openrc-run` as their interpreter. When `openrc-run` executes a script, it sources `/etc/conf.d/<service>` automatically before running any functions, separating mutable configuration from executable service logic.

A modern OpenRC script uses declarative variables (`command`, `command_args`, `command_user`) rather than custom `start()`/`stop()` shell boilerplate, allowing `openrc-run` to handle privilege dropping, cgroup placement (when enabled), and supervision uniformly:

```sh
#!/sbin/openrc-run

name="telemetry-agent"
description="Host metrics and health telemetry daemon"

command="/usr/local/bin/telemetry-agent"
command_args="${TELEMETRY_ARGS:---listen 127.0.0.1:9100}"
command_user="telemetry:telemetry"
command_background=true
pidfile="/run/${RC_SVCNAME}.pid"

# Redirect stdout/stderr to dedicated log files when running in background
output_log="/var/log/${RC_SVCNAME}.log"
error_log="/var/log/${RC_SVCNAME}.err"

depend() {
    need net localmount
    use logger dns
    after firewall
}

start_pre() {
    checkpath --directory --owner "${command_user}" --mode 0750 /var/lib/telemetry
}
```

Key `openrc-run` primitives demonstrated here:

- `checkpath`: Safely creates directories or files with exact ownership and permissions while refusing to follow symlinks (preventing symlink-attack privilege escalation during root-executed `start_pre()`).
- `RC_SVCNAME`: Expands to the invoked service name, enabling **multiplexed services** (for example, symlinking `net.eth0 -> net.lo` or `agetty.ttyS0 -> agetty` reads `/etc/conf.d/agetty.ttyS0` automatically).
- `extra_commands` / `extra_started_commands`: Registers custom actions such as `reload` or `checkconfig` alongside standard `start`, `stop`, `restart`, and `status`.

## The Dependency Solver and Virtual Services

Rather than relying on numeric `SXX` prefixes, OpenRC builds a directed acyclic graph (DAG) from each script's `depend()` function and caches the resolved graph in `/run/openrc/deptree` (or `/libexec/rc/cache/deptree`).

### Ordering and Requirement Directives

Inside `depend()`, OpenRC supports seven core directives:

| Directive | Requirement Strength | Ordering Effect | Behavior on Dependency Failure |
| :--- | :--- | :--- | :--- |
| `need <svc>` | Hard requirement | Starts `<svc>` first | Refuses to start this service if `<svc>` fails |
| `use <svc>` | Soft (only if in runlevel) | Starts `<svc>` first if scheduled | Ignored if `<svc>` is absent or fails |
| `want <svc>` | Weak requirement | Starts `<svc>` first, attempts to start it even if not in runlevel | Continues starting even if `<svc>` fails |
| `before <svc>` | None | Forces this service to start before `<svc>` | No failure propagation |
| `after <svc>` | None | Forces this service to start after `<svc>` | No failure propagation |
| `provide <virt>` | Virtual capability | Satisfies any `need <virt>` or `use <virt>` | Allows multiple implementations |
| `keyword <tag>` | Environment filter | Skips service in matching environments (e.g., `-docker`, `-lxc`, `-prefix`) | Service is treated as inactive/satisfied |

### Virtual Services and Multiplexed Providers

The `provide` directive decouples consumers from concrete implementations. For example, `rsyslog`, `syslog-ng`, and `busybox-syslogd` all declare `provide logger` in their `depend()` blocks, while `dhcpcd`, `NetworkManager`, and `netifrc` declare `provide net`. Application services simply declare `use logger` or `need net`, allowing administrators to swap logging or networking stacks without editing downstream service scripts.

## Supervision with `supervise-daemon` and Parallel Execution

Historically, OpenRC relied on `start-stop-daemon` and PID files, meaning crashed daemons stayed dead until an administrator intervened. Modern OpenRC (0.42+) ships **`supervise-daemon`**, a lightweight process supervisor that runs foreground daemons and automatically restarts them on unexpected exit.

Enable `supervise-daemon` in any service script by setting `supervisor`:

```sh
#!/sbin/openrc-run

name="edge-proxy"
command="/usr/bin/edge-proxy"
command_args="--foreground"
command_user="proxy:proxy"

supervisor="supervise-daemon"
respawn_delay=3
respawn_max=10
respawn_period=60
```

With `supervisor="supervise-daemon"`, `command_background` and `pidfile` are unnecessary because `supervise-daemon` keeps the child attached directly to its process tree and tracks its exit status via `waitpid()`. `respawn_max=10` within `respawn_period=60` prevents tight crash loops from saturating CPU.

To unlock parallel boot and capture early boot output in `/etc/rc.conf`:

```sh
# /etc/rc.conf
rc_parallel="YES"
rc_logger="YES"
rc_log_path="/var/log/rc.log"
```

> [!WARNING]
> When `rc_parallel="YES"` is enabled, service stdout/stderr lines from concurrent startups interleave on the console. Enable `rc_logger="YES"` simultaneously so `/var/log/rc.log` preserves structured start/stop diagnostics, and verify that every custom script declares complete `need`/`after` edges—missing edges that happened to pass under serial execution will race under `rc_parallel="YES"`.

## Building and Testing a Custom OpenRC Service

To deploy the `telemetry-agent` service into the `default` runlevel with clean configuration separation:

```bash
# 1. Create the configuration file
cat <<'EOF' > /etc/conf.d/telemetry-agent
TELEMETRY_ARGS="--listen 0.0.0.0:9100 --interval 15s"
EOF

# 2. Mark the init script executable
chmod 0755 /etc/init.d/telemetry-agent

# 3. Register the service in the default runlevel and rebuild the dependency tree
rc-update add telemetry-agent default

# 4. Validate, start, and inspect status
rc-service telemetry-agent start
rc-service telemetry-agent status
rc-status default
```

## Failure Modes and Debugging

1. **Stale dependency cache (`deptree`)**: Editing `depend()` in `/etc/init.d/<service>` does not take effect immediately if OpenRC's cached `deptree` is newer than the script's mtime or if a generator modified runlevels. Force a full cache rebuild with `rc-update -u`.
2. **`rc-service` interactive debugging**: When a service silently fails during startup, invoke it with `--debug` to trace every shell expansion and `start-stop-daemon` / `supervise-daemon` invocation:

```bash
rc-service telemetry-agent --debug start
```

3. **Missing `pidfile` with `command_background=true`**: If `command_background=true` is set without `pidfile`, `openrc-run` fails immediately because `start-stop-daemon --background` has no way to track or stop the detached process. Either define `pidfile="/run/${RC_SVCNAME}.pid"` (with a daemon that stays in the foreground so `start-stop-daemon --make-pidfile` writes the true PID) or switch to `supervisor="supervise-daemon"`.
4. **Crashed state lockouts**: When a supervised or backgrounded process dies unexpectedly, `rc-status` reports it as `crashed` rather than `stopped`. Dependent services with `need` will not restart until the crashed service is cleared via `rc-service <name> zap` or `rc-service <name> restart`.
5. **Container `keyword` omissions**: Hardware-facing services (`udev`, `hwclock`, `modules`) fail inside unprivileged containers unless their `depend()` block includes `keyword -docker -lxc -podman -systemd-nspawn`. OpenRC checks `$RC_UNAME` and `/proc/1/environ` cgroup hints to skip incompatible services automatically.
