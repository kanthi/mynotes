---
title: A Brief History of Init Systems
---

# A Brief History of Init Systems

Every Linux distribution's service architecture is shaped by how it fulfills—or works around—the kernel's minimal contract for Process ID 1 (PID 1). Over five decades of Unix and Linux evolution, init systems have progressed from sequential shell-script runners to event-driven daemons, dependency-solving graph engines, and supervision-first process trees.

## The PID 1 Contract and Kernel-to-Userspace Handoff

At the end of kernel initialization (`kernel_init()` in `init/main.c`), the Linux kernel mounts the root filesystem (or executes `/init` in an initramfs) and attempts to `execve()` the first userspace program. By default, it searches `/sbin/init`, `/etc/init`, `/bin/init`, and `/bin/sh` in order, unless overridden by `init=` on the kernel command line.

Once spawned, PID 1 carries three unique responsibilities enforced directly by the Linux kernel:

1. **Immortality requirement**: If PID 1 exits or terminates due to an unhandled signal, the kernel immediately panics with `Kernel panic - not syncing: Attempted to kill init!`.
2. **Signal immunity**: The kernel strips default termination behavior for `SIGKILL` and `SIGSTOP` on PID 1 (`SIGNAL_UNKILLABLE`). PID 1 only receives signals for which it explicitly registers a signal handler.
3. **Orphan adoption and zombie reaping**: Whenever a parent process exits before its children, the kernel reparents those orphaned processes to PID 1 (or to the nearest ancestor marked with `prctl(PR_SET_CHILD_SUBREAPER)`). PID 1 must periodically call `waitpid(-1, &status, WNOHANG)` on `SIGCHLD` to reap exited children; otherwise, zombie entries accumulate until the kernel's PID table (`pid_max`) is exhausted.

Every init system—whether 50 lines of C or a full system manager—must implement this core loop.

```c
/* Minimal PID 1 reaper loop illustrating the kernel contract */
#include <sys/wait.h>
#include <unistd.h>

int main(void) {
    /* Spawn child services here with fork() + execve() */
    for (;;) {
        int status;
        /* Reap any orphaned or direct children without blocking indefinitely */
        if (waitpid(-1, &status, 0) <= 0) {
            sleep(1);
        }
    }
}
```

## SysVinit and Sequential Runlevels

Derived from AT&T Unix System V in the 1980s, `sysvinit` became the standard Linux init system through the 1990s and 2000s. Its design centers on `/etc/inittab` and discrete system states called **runlevels**:

- `0`: Halt
- `1` or `S`: Single-user recovery mode
- `2`–`5`: Multi-user states (historically varying between Debian, where `2`–`5` were identical, and Red Hat, where `3` was console multi-user and `5` started X11)
- `6`: Reboot

Entering a runlevel executes `/etc/rc.d/rc` (or `/etc/init.d/rc`), which iterates sequentially through symlinks in `/etc/rcN.d/` named `KXXname` (kill) and `SXXname` (start), ordered lexicographically by their two-digit numeric prefix `XX`.

While simple to inspect, SysVinit introduced severe operational failure modes on modern hardware:

- **Double-forking and PID file races**: Because SysVinit did not supervise child processes, daemons had to detach themselves via double-`fork()`, `setsid()`, closing standard file descriptors, and writing their PID to `/var/run/<name>.pid`. If a daemon crashed, SysVinit had no notification mechanism and left stale PID files behind.
- **Serial boot bottlenecks**: `S20networking` blocked `S30sshd` strictly in sequence, wasting multi-core CPU capacity and stalling boot while waiting for slow hardware or DHCP leases.
- **Static ordering fragility**: Adding a new service required manually picking a numeric slot (`S25` vs `S26`), which broke down across third-party packages and hot-plugged USB/network devices.

## Upstart and launchd: The Event-Driven Transition

In 2006, Ubuntu introduced **Upstart** (also adopted by RHEL 6 and ChromeOS) to address hot-plug hardware and asynchronous kernel events. Instead of numeric runlevels, Upstart reacted to emitted events such as `startup`, `net-device-up`, and `mounted`.

```text
[udev: block device added] --> [Upstart event: block-device-added]
                                      |
                                      v
                           [mountall] --> [event: filesystem]
                                                |
                                                v
                                         [start sshd]
```

Upstart replaced SysVinit's shell boilerplate with concise job files and supervised foreground processes directly. However, its purely event-driven model inverted dependency logic: expressing "start service A only when both B and C are ready, and start B because A needs it" proved awkward with `start on (started B and started C)`, because events represent state *transitions* rather than persistent state.

Around the same period (2005), Apple introduced **launchd** in macOS. `launchd` pioneered **socket activation**: PID 1 opens listening sockets on behalf of services before starting them, passing the open file descriptors via `execve()`. Clients connecting to a socket block briefly in the kernel's listen queue while `launchd` spawns the daemon on demand, eliminating explicit ordering dependencies between communicating services.

## Dependency-Based and Supervision-First Lineages

Two distinct philosophies emerged outside the SysVinit/Upstart mainstream, both remaining active in 2025–2026 production distributions.

### OpenRC and Declarative Dependency Graphs

Created by Roy Marples for Gentoo (and adopted by Alpine Linux and Artix), **OpenRC** kept compatibility with `/sbin/init` (such as SysVinit or BusyBox `init`) while replacing numeric `SXX` symlinks with a dependency solver. Service scripts declare `need`, `use`, `after`, and `before` relationships, allowing OpenRC to compute a directed acyclic graph (DAG), cache it, and start independent services in parallel.

### daemontools, runit, and s6

In the late 1990s, Dan J. Bernstein's **daemontools** rejected daemonization altogether. Under `daemontools`, services run in the foreground without writing PID files; a dedicated supervisor process (`supervise`) holds open pipes to a dedicated logger (`multilog`), guaranteeing that crashes are caught immediately via `waitpid()` and logs are never lost.

**runit** (Gerrit Pape, 2004, used by Void Linux) and **s6** (Laurent Bercot, used by Alpine containers, Artix, and Adelie Linux) refined this lineage into complete PID 1 systems. `s6` added synchronous readiness notification via file descriptors, eliminating the `sleep` heuristics that plagued early supervisors, and paired with `s6-rc` to provide a compiled dependency graph for one-shot initialization tasks.

## The systemd Consolidation Era (2010–2026)

Introduced in 2010 by Lennart Poettering and Kay Sievers, **systemd** combined `launchd`-style socket activation, Linux control groups (`cgroups`), `udev` device events, and a declarative unit graph into a single Linux-native system manager.

Three Linux kernel mechanisms enabled systemd to solve problems that portable POSIX init systems could not:

1. **Control groups (`cgroups v2`)**: Every service runs inside a dedicated cgroup slice (such as `/sys/fs/cgroup/system.slice/sshd.service`). Even if a daemon forks worker processes or escapes via double-forking, the kernel attributes every descendant PID to that cgroup, enabling accurate resource accounting, OOM handling (`systemd-oomd`), and guaranteed cleanup on stop.
2. **Socket and D-Bus activation**: Services can be started lazily on first client connection or in parallel with their clients, because the listening socket stays open in PID 1 across daemon restarts.
3. **Structured readiness (`sd_notify`)**: Daemons signal exact readiness (`READY=1`) and watchdog heartbeats (`WATCHDOG=1`) over a Unix datagram socket (`NOTIFY_SOCKET`), rather than relying on PID file creation.

By 2025–2026, systemd has expanded beyond service startup into unified image and privilege management (`systemd-sysext` for composable `/usr` extensions, `ukify` for Unified Kernel Images, `varlink` JSON IPC for low-overhead daemon communication, and `run0` as a transient-unit replacement for SUID `sudo`). At the same time, its tight coupling to Linux-specific kernel APIs and large codebase keeps minimalists invested in OpenRC, `runit`, and `s6` for containers, embedded devices, and musl-based distributions.

## Comparative Architecture Matrix

| Dimension | SysVinit | Upstart | OpenRC | runit | s6 / s6-rc | systemd |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Execution Model** | Sequential shell scripts | Event-driven jobs | Dependency-ordered scripts | 3-stage + supervision tree | Supervision tree + compiled DAG | Declarative unit graph |
| **Process Tracking** | PID files (racy) | `ptrace` / `fork` tracking | PID files or `supervise-daemon` | Direct parent-child `waitpid` | Direct parent-child `waitpid` | Kernel `cgroups v2` |
| **Readiness Protocol** | Exit code of init script | `SIGSTOP` / D-Bus / exit | Script exit or `supervise-daemon` | Optional `./check` polling | `notification-fd` pipe | `sd_notify` / socket activation |
| **Logging** | `syslog` (post-startup) | `/var/log/upstart/` | `syslog` or `rc_logger` | Dedicated `svlogd` pipe | Dedicated `s6-log` pipe | `journald` (structured binary) |
| **Portability** | POSIX / Unix | Linux-only | Linux, BSD | POSIX / Unix | POSIX / Unix | Linux-only (`cgroups`, `epoll`) |
| **Primary Failure Mode** | Stale PID files, serial stalls | Event-ordering deadlocks | Shell script fragility | Unsupervised one-shot scripts | Higher initial setup complexity | Cgroup/unit cycle misconfigs |

For deeper implementation details on the three active architectures in modern distribution engineering, see [Deep Dive: systemd Targets, Units, and Dependencies](02-deep-dive-systemd.md), [OpenRC: Dependency-Based Service Management](03-openrc-dependency-management.md), and [s6 and runit: The Minimalist Approach](04-s6-and-runit-minimalist-init.md).
