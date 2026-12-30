---
title: Intro
---

# Intro

Measure subsystem health over time and debug *why* a host is slow or stuck: virtual memory, disks, CPUs, per-process I/O and bandwidth, open files, and syscall/library traces.

## Commands in this part

| Command | Role |
|---------|------|
| [`vmstat`](01-vmstat.md) | vmstat reports virtual memory, process run/block queues, CPU, and I/O counters in a compact table. |
| [`iostat`](02-iostat.md) | iostat (from the sysstat package) reports CPU utilization and per-device I/O rates, queue depth, await, and utilization. |
| [`mpstat`](03-mpstat.md) | mpstat (sysstat) reports CPU utilization, optionally per logical CPU, so you can see single-thread bottlenecks,… |
| [`sar`](04-sar.md) | sar (System Activity Reporter, sysstat) prints live and historical metrics: CPU, memory, load, disk, network, and more. |
| [`lsof`](05-lsof.md) | lsof lists open files. |
| [`strace`](06-strace.md) | strace traces system calls and signals for a process. |
| [`perf`](07-perf.md) | perf is Linux’s primary performance analysis suite. |
| [`btop`](08-btop.md) | btop is a modern, interactive resource monitor with a polished TUI: CPU (often per-core with clocks/temps when… |
| [`ltrace`](09-ltrace.md) | ltrace intercepts and prints dynamic library calls of a process (similar to how strace prints syscalls). |
| [`pmap`](10-pmap.md) | pmap prints a process's memory map (size, RSS, dirty per mapping); the first step in hunting native leaks that heap profilers miss. |
| [THP (`/sys/kernel/mm/transparent_hugepage`)](11-transparent-huge-pages.md) | Transparent Huge Pages: read the policy, find who holds 2 MiB pages (`AnonHugePages`), and opt in or out with `madvise`/`prctl`. |
| [PSI (`/proc/pressure`, cgroup `*.pressure`)](12-pressure-stall-information.md) | Pressure Stall Information: share of time tasks are stalled on CPU, memory or I/O — `some` vs `full`, averages and triggers. |
| [vDSO (`[vdso]`, `[vvar]`)](13-vdso.md) | The kernel-provided shared object that answers `clock_gettime`, `gettimeofday`, `time`, `getcpu` and `getrandom` without a syscall — why `strace` and seccomp never see them, and when they fall back. |
| [/proc](14-proc-is-the-api.md) | /proc Is the API: Rebuilding ps Columns from stat, status and smaps_rollup |
| [pagemap](15-proc-pagemap.md) | /proc/PID/pagemap: Reading Your Own Page Tables |
| [`iotop`](16-iotop.md) | iotop is a live `top`-like monitor showing real-time disk reads, writes, and I/O wait per process. |
| [`pidstat`](17-pidstat.md) | pidstat (sysstat) prints timestamped per-process/thread CPU, memory, page faults, context switches, and disk I/O over intervals. |
| [`nethogs`](18-nethogs.md) | nethogs groups live network send/receive bandwidth by process and PID. |

## Which monitor should I use?

| Bottleneck Symptom | Start With | Then Drill Down With |
|--------------------|------------|----------------------|
| High load / CPU / memory pressure | `vmstat 1` & `btop` | `mpstat -P ALL 1`, `pidstat -t 1` |
| Disk saturated (`%util` / high `await`) | `iostat -xz 1` | `sudo iotop -oP` (who is writing?) |
| Network link saturated | `nethogs` (by PID) | `ss -tunap`, `tcpdump` |
| Process stuck or failing silently | `strace -p PID` | `ltrace`, `lsof -p PID` |
| Native memory leak | `pmap -x PID` | `perf` / `gdb` |

## Suggested starting points

1. Load vs I/O vs CPU: `vmstat`, `iostat`, `mpstat`, `sar`.
2. Per-process I/O, CPU/threads, and bandwidth: `iotop`, `pidstat`, `nethogs`.
3. Who holds a file or port: `lsof`.
4. Why a process fails: `strace` (syscalls), `ltrace` (library calls).
5. Hotspots: `perf` (and interactive `btop` for a dashboard).
6. RSS keeps growing: `pmap` (which mapping?), then `strace`/`bpftrace` and `gdb` (who maps it?).
7. RSS jumps or latency spikes after a THP policy change: Transparent Huge Pages (`AnonHugePages`, `/proc/vmstat` `thp_*`, `compact_stall`).
8. Latency without obvious saturation: `/proc/pressure/*` and the service cgroup's `*.pressure` (`some` vs `full`).
9. Timestamps look slow, or `strace` shows no clock reads: the vDSO (`[vdso]` in `/proc/PID/maps`, `current_clocksource`).

## Related parts

- Processes and jobs — PIDs and signals
- Storage and filesystems — disk health and space
- Networking — `ss`/`tcpdump`/`iperf3` for network-bound issues

Continue with the individual command pages in this part.
