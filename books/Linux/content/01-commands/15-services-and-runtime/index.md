---
title: Intro
---

# Intro

Control the running system under systemd: units, journals, kernel parameters, reboot/shutdown, transient jobs, sessions, modules, cgroup resource monitoring (`systemd-cgtop`), and container CLI (`podman`).

## Commands in this part

| Command | Role |
|---------|------|
| [`systemctl`](01-systemctl.md) | systemctl is the primary interface to systemd: start/stop units, enable on boot, inspect status, and list dependencies. |
| [`journalctl`](02-journalctl.md) | journalctl queries the systemd journal — structured logs from the kernel, services, and many applications. |
| [`sysctl`](03-sysctl.md) | sysctl reads and writes kernel parameters exposed under /proc/sys/. |
| [`shutdown`](04-shutdown.md) | shutdown schedules a system power-off, halt, or reboot and notifies logged-in users. |
| [`reboot`](05-reboot.md) | reboot restarts the system. |
| [`podman`](06-podman.md) | podman is a daemonless OCI container engine with a CLI largely compatible with Docker. |
| [`systemd-run`](07-systemd-run.md) | systemd-run creates transient units on the fly: one-shot commands, background services, or temporary timers without… |
| [`systemd-analyze`](08-systemd-analyze.md) | systemd-analyze diagnoses boot performance and unit graphs: how long boot took, which units delayed it, whether unit… |
| [`loginctl`](09-loginctl.md) | loginctl manages systemd-logind seats, sessions, and users: who is logged in, idle hints, kill sessions, and… |
| [`modprobe`](10-modprobe.md) | modprobe loads and unloads kernel modules, resolving dependencies via modules.dep — preferred over raw insmod/rmmod… |
| [`systemd-creds`](11-systemd-creds.md) | systemd-creds encrypts, decrypts, and inspects service credentials for LoadCredentialEncrypted= / credstore. |
| [`unshare` / `nsenter`](12-unshare.md) | unshare runs a program in new namespaces (user, net, pid, mount, uts, time); nsenter joins the namespaces of a running process. |
| [systemd sysext](13-systemd-sysext.md) | systemd-sysext |
| [systemd boot units](14-systemd-early-boot-units.md) | systemd early-boot units |
| [cgroup v2 limits](15-cgroup-v2-cpu-memory-limits.md) | Reading cgroup v2 CPU and Memory Limits |
| [containers from scratch](16-containers-from-scratch.md) | Containers from Scratch: unshare, mount and pivot_root |
| [`systemd-cgtop`](17-systemd-cgtop.md) | systemd-cgtop shows live CPU, memory, and disk I/O aggregated by systemd cgroup/service. |

## Suggested starting points

1. Services: `systemctl` status/start/enable; logs: `journalctl`; live per-service resource usage: `systemd-cgtop`.
2. Kernel tunables: `sysctl`; modules: `modprobe`.
3. Power: `shutdown`/`reboot` (prefer coordinated maintenance).
4. Ad-hoc units/timers: `systemd-run`; boot analysis: `systemd-analyze`.
5. User sessions / linger: `loginctl`.
6. Containers: `podman`.
7. Service secrets: `systemd-creds` + `LoadCredentialEncrypted=`.
8. Namespaces and sandboxes: `unshare` to create, `nsenter` to debug from the host.

## Related parts

- Scheduling — cron vs timers
- Logging — classic log tools alongside the journal
- Processes and jobs — when a unit is really a process tree

Continue with the individual command pages in this part.
