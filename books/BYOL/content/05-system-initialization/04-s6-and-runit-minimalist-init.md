---
title: 's6 and runit: The Minimalist Approach'
---

# s6 and runit: The Minimalist Approach

Supervision-first init systems—led by **runit** and **s6**—reject both PID files and monolithic system managers. Instead of guessing whether a double-forked daemon is alive, every service runs in the foreground as a direct child of a dedicated supervisor process. If a service exits, the kernel delivers `SIGCHLD` synchronously to its parent supervisor, which logs the event and restarts the process immediately with zero race conditions.

## Supervision-First Design: Why Process Trees Beat PID Files

Traditional init scripts lose process ownership the moment a daemon double-forks. Supervision trees invert this model:

- **Direct parent-child ownership**: Each service has its own tiny supervisor (`runsv` in `runit`, `s6-supervise` in `s6`) whose sole responsibility is `fork()`, `execve()`, and `waitpid()`.
- **Dedicated pipe-connected loggers**: Standard output and standard error from the service flow through a persistent OS pipe held open by the supervisor into a companion logger process (`svlogd` or `s6-log`). Even if the service crashes and restarts, the pipe stays open, guaranteeing zero dropped log lines during crashes or log rotation.
- **No dynamic memory allocation in PID 1**: Both `runit` and `s6-svscan` operate with fixed, minimal memory footprints (often under 1 MiB RSS), making them immune to OOM-induced PID 1 failures and ideal for embedded systems, minimal distributions (Void Linux, Alpine, Artix), and OCI containers.

```text
PID 1 (runit / s6-svscan)
 ├── supervisor (service A)
 │    ├── daemon A (foreground) ──stdout/stderr──┐
 │    └── logger (svlogd / s6-log) <─────────────┘
 └── supervisor (service B)
      ├── daemon B (foreground) ──stdout/stderr──┐
      └── logger (svlogd / s6-log) <─────────────┘
```

## runit: Three-Stage Boot and Service Directories

`runit` splits the entire lifecycle of a Linux host into three deterministic stages:

1. **Stage 1 (`/etc/runit/1`)**: Runs once at boot to mount virtual filesystems, check root/local filesystems, configure early networking/sysctl, and create `/etc/runit/stopit` (with permissions `0000` until shutdown). If Stage 1 exits non-zero, `runit` drops to an emergency shell.
2. **Stage 2 (`/etc/runit/2`)**: Runs continuously for the system's uptime. Typically executes `runsvdir -P /run/runit/runsvdir/current`, which scans the service directory every 5 seconds and spawns one `runsv` supervisor per subdirectory.
3. **Stage 3 (`/etc/runit/3`)**: Executes when `reboot` or `poweroff` triggers shutdown. Sends `TERM` to all `runsv` supervisors, waits up to a configured timeout, unmounts filesystems, and halts or reboots the kernel.

### Service Directory Layout and `sv` Control

A `runit` service is a directory (commonly stored in `/etc/sv/<name>` and enabled by symlinking into `/var/service/` or `/run/runit/runsvdir/current/`):

```text
/etc/sv/caddy/
├── run          # Executable script; MUST end with `exec <daemon>`
├── finish       # Optional cleanup script run after `run` exits
├── down         # Optional empty file; prevents auto-start at boot
├── check        # Optional script used by `sv check` for readiness
└── log/
    └── run      # Companion logger script running `svlogd`
```

Manage live services using `sv` and drop privileges or apply resource limits inside `run` scripts with `chpst`:

```bash
# Check status of all enabled services
sv status /var/service/*

# Start, stop, or send SIGHUP to reload configuration
sv up caddy
sv down caddy
sv hup caddy

# Wait up to 10 seconds for a service (and its ./check script) to be ready
sv -w 10 check postgresql
```

Inside `run`, `chpst` replaces `su`/`sudo` and `ulimit` wrappers without leaving an intermediate shell process behind:

```sh
#!/bin/sh
exec 2>&1
exec chpst -u caddy:caddy -n -5 -o 65536 /usr/bin/caddy run --config /etc/caddy/Caddyfile
```

## s6 and s6-rc: Fine-Grained Supervision and Dependency Graphs

While `runit` is deliberately austere, **s6** (paired with `s6-linux-init` for PID 1 and `s6-rc` for dependency management) solves two architectural gaps in `runit`: synchronous readiness notification and ordered one-shot initialization.

### s6-svscan, s6-supervise, and Readiness Notification

In `runit`, `runsvdir` polls `/var/service` every 5 seconds, and `sv start` relies on polling `./check` scripts. `s6` eliminates polling entirely:

- **Event-driven control**: `s6-svscan` monitors `/run/service` via `s6-svscanctl` and reacts immediately when services are added or removed.
- **Synchronous readiness (`notification-fd`)**: If a service directory contains a file named `notification-fd` containing a file descriptor number (for example, `3`), `s6-supervise` opens that pipe before spawning the daemon. When the daemon finishes binding its sockets and writes a newline (`\n`) to FD `3`, `s6-supervise` broadcasts a readiness event immediately over its control FIFO. Clients running `s6-svwait -U /run/service/<name>` unblock within microseconds of true readiness—no `sleep 2` hacks required.
- **Legacy daemon polling (`s6-notifyoncheck`)**: For daemons that do not natively support `notification-fd`, wrapping the command with `s6-notifyoncheck` runs a `./data/check` probe in the background and writes the newline to `notification-fd` once the probe succeeds.

### s6-rc: Compiled Dependency Graphs for Oneshot and Longrun Services

Raw process supervisors (`runsv`, `s6-supervise`) only manage long-running daemons (`longrun`). Booting a full distribution also requires ordered one-shot tasks (`oneshot`) such as mounting filesystems, loading kernel modules, and configuring firewall rules.

`s6-rc` bridges this gap by compiling human-readable service definitions from `/etc/s6-rc/source/` into a binary, cycle-free dependency database in `/etc/s6-rc/compiled/`:

- **`oneshot`**: Contains `up` and optional `down` scripts executed sequentially/in-parallel according to `dependencies.d/`.
- **`longrun`**: Contains `run`, optional `finish`, `notification-fd`, and `dependencies.d/` entries; managed by `s6-supervise`.
- **`bundle`**: Groups multiple services under a single name (analogous to `systemd` targets or OpenRC runlevels).

```bash
# Compile the source service definitions into an immutable binary database
s6-rc-compile /etc/s6-rc/compiled-v2 /etc/s6-rc/source

# Atomically transition a running system to the new service graph without rebooting
s6-rc-update /etc/s6-rc/compiled-v2

# Bring up a bundle or inspect the active dependency state
s6-rc -u change default
s6-rc-db -d list all
```

## Practical Example: Supervised Service with Dedicated Logger

The following side-by-side definitions supervise a lightweight Go API service (`api-gw`) running as user `apigw` with automatic log rotation capped at 10 files of 10 MiB each.

### runit Implementation

```sh
# /etc/sv/api-gw/run
#!/bin/sh
exec 2>&1
exec chpst -u apigw:apigw /usr/local/bin/api-gw --listen :8080
```

```sh
# /etc/sv/api-gw/log/run
#!/bin/sh
mkdir -p /var/log/api-gw
exec chpst -u _log:_log svlogd -tt /var/log/api-gw
```

Configure rotation in `/var/log/api-gw/config`:

```text
s10485760
n10
```

### s6 Implementation

`s6` service scripts commonly use `execlineb` (a tiny, non-interactive script interpreter that avoids shell overhead and variable-quoting bugs), though POSIX `/bin/sh` works equally well:

```text
# /etc/s6/sv/api-gw/run
#!/usr/bin/execlineb -P
fdmove -c 2 1
s6-setuidgid apigw
/usr/local/bin/api-gw --listen :8080
```

```text
# /etc/s6/sv/api-gw/log/run
#!/usr/bin/execlineb -P
s6-setuidgid _log
s6-log -b -- t s10485760 n10 /var/log/api-gw
```

Notice `fdmove -c 2 1` redirects stderr to stdout so `s6-log` captures both streams, while `-b` enables blocking writes so log lines are never truncated under bursty output and `t` prepends monotonic TAI64N nanosecond timestamps.

## Container PID 1 and Minimalist Init Trade-offs

In OCI containers (Docker, Podman, Kubernetes), running a naive `/bin/sh -c "app"` as PID 1 breaks signal handling and leaks zombie processes whenever `app` spawns subprocesses. `s6-overlay` (built on `s6` and `s6-rc`) and `runit` solve this cleanly in containers that must run a sidecar alongside a main process (such as `nginx` + `php-fpm` or an application + metrics exporter): they reap all zombies, forward `SIGTERM` cleanly during `docker stop`, and rotate logs without `systemd`'s cgroup delegation requirements.

Watch for three common failure modes when deploying `runit` or `s6`:

1. **Omitting `exec` in shell `run` scripts**: Writing `/usr/bin/daemon` instead of `exec /usr/bin/daemon` leaves `/bin/sh` as the direct child of `runsv` or `s6-supervise`. Signals sent via `sv term` or `s6-svc -t` hit the shell rather than the daemon, leaving orphaned processes behind on restart.
2. **Tight crash loops in `run`**: If a binary exits immediately due to a missing config file, `runsv` and `s6-supervise` will restart it once per second indefinitely, filling logs. Use `finish` scripts to detect rapid failures (via exit code `$1` and `$2`) and sleep briefly or invoke `s6-svc -Od` / `sv down` after repeated crashes.
3. **Missing `notification-fd` in dependent services**: Ordering `app` after `db` in `s6-rc` without setting `notification-fd` in `db` only waits until `s6-supervise` *spawns* `db`, not until `db` opens its TCP port. Always pair `s6-rc` dependencies with `notification-fd` or `s6-notifyoncheck`.
