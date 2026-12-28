---
title: Linux 7.4 — What to Check Before Upgrading
---

# Linux 7.4 — What to Check Before Upgrading

Linux 7.4 was released on 20 December 2026 as the current mainline kernel. As with every mainline release, most administrators will meet it through a distribution kernel weeks or months later, not by building it themselves — but the release notes decide what will change under your workloads when it arrives, and a few items deserve a check before, not after, the upgrade. This chapter picks out the changes that matter operationally and turns them into a pre-upgrade checklist, building on [Kernel Updates, Reboots and Livepatch](02-kernel-updates-reboots-and-livepatch.md).

> [!IMPORTANT]
> Do not plan a multi-year deployment around 7.4 on the assumption that it is the 2026 long-term-support (LTS) kernel. At release time kernel.org listed 7.4 as mainline, and the LTS designation for the 7.3/7.4 pair had not been settled there, however likely 7.3 looked. Check the kernel.org releases table before committing a fleet to either series.

## Changes most likely to affect a running system

### Oversubscribed VMs: `steal_governor`

When several virtual machines oversubscribe a host — say four 16-vCPU guests on 32 physical CPUs — a vCPU holding a spinlock can be preempted while its peers spin waiting for it, burning the very CPU time that is scarce. The new `steal_governor` driver watches *steal time* (time a vCPU was runnable while the hypervisor ran something else) and, as contention rises, concentrates the guest's work on a smaller set of preferred CPUs, expanding the set again as contention falls. It respects existing CPU affinity and needs no communication between guests. In the reported benchmarks — two VMs sharing 50 physical cores on PowerPC — kernel compilation time fell by 14% and some hackbench workloads by up to 44%.

If you run oversubscribed guests, this is the headline: check whether your distribution enables the driver, and compare steal time before and after.

```bash
# Steal time is the %st column; watch it under load
top -b -n 1 | head -n 5
grep -E '^cpu ' /proc/stat
```

### Data paths: io_uring, DMA-BUF, and NVMe

io_uring can now move data directly between DMA-BUF descriptors — the shared buffers GPUs and other accelerators use — and block devices, without copying through main RAM. In 7.4 only NVMe block devices are supported; filesystem direct I/O may follow. This matters for AI training/inference pipelines, video capture, and similar GPU-to-storage paths, and is irrelevant to a general-purpose server — know which of your machines are which before scheduling around it.

### TCP ROCCET for cellular links

ROCCET is a new TCP congestion-control algorithm, derived from CUBIC, aimed at cellular networks: it watches round-trip time and ACK arrival rate to detect bottleneck buffers filling and backs off before loss, with a modified slow start. In 5G measurements it reportedly cut latency while keeping throughput comparable to CUBIC. It is an addition to the toolbox, not a new default — relevant if you operate mobile/Wi-Fi-heavy paths or tethered fleets, and something to test explicitly rather than inherit silently:

```bash
sysctl net.ipv4.tcp_congestion_control
sysctl net.ipv4.tcp_available_congestion_control
```

### Process and debugging details

- **`close_range()` gains two flags.** `CLOSE_RANGE_EXCEPT` operates on all descriptors *outside* the given range, and `CLOSE_RANGE_CLOEXEC_ONLY` closes only close-on-exec descriptors in range; they combine. File-descriptor cleanup on `execve()` and exit also got faster — one benchmark closing a million descriptors dropped from 484 ms to 337 ms. Long-running services that fork workers with large descriptor tables should feel this.
- **Sparse core dumps over sockets.** Core dumps sent to a socket handler no longer transmit the zero pages of reserved-but-unused memory, and the receiving side can select which memory types to include, independently of the crashing process's `coredump_filter`. A selftest example transferred 1.4 MB for a 1 GB core dump. If you collect cores centrally, check your handler understands the sparse format before the kernel starts offering it.
- **sched_ext grows up.** BPF schedulers gain proxy execution (a task blocked on a mutex donates its scheduling context to the lock holder so it releases sooner) and lazy preemption, narrowing the gap with the built-in fair scheduler. eBPF also gains faster bounded-loop verification, indirect calls, and stack-unwinding instructions for Rust panics and C++ exceptions.
- **ARM virtualisation on s390.** KVM-accelerated ARM guests can run on IBM Z systems that support both instruction sets — niche, but a first.

### Defaults and removals to verify

- **HDMI 2.1 on by default on supported AMD GPUs**, including Fixed Rate Link (4K at 120 Hz on compatible hardware), variable refresh rate, and auto low-latency mode. Desktop and signage fleets should expect display behaviour to change on upgrade; test the actual monitors.
- **The C Binder driver is removed.** Android's IPC mechanism now exists only as the Rust implementation, which modern Android already uses. Anything still depending on the C driver — older Android-based or Binder-dependent systems — must be migrated before this kernel.
- **Btrfs v1 space cache is removed**, and **the old cgroup v1 memory soft-limit machinery is removed**. Both were long superseded, but "long superseded" is exactly what legacy images and hand-tuned cgroup v1 setups still rely on. Grep your configuration for them rather than assuming.

## Pre-upgrade checklist

1. **Confirm the series you are actually adopting.** Mainline 7.4, a distribution kernel based on it, or staying on a stable/LTS series are three different commitments. Record which, and why, alongside the fallback kernel from the previous chapter.
2. **Inventory the affected surfaces:** oversubscribed VMs (steal time), GPU/NVMe data paths, cellular or Wi-Fi TCP paths, central core-dump collection, AMD HDMI displays, Binder, Btrfs filesystems, and any cgroup v1 usage.
3. **Check out-of-tree modules and Secure Boot** against the target kernel, as always — a mainline-based kernel makes DKMS and signing problems more likely, not less.
4. **Boot it on a clone first**, then verify the workload, not just the version:

```bash
uname -r
systemctl is-system-running
journalctl -b -p warning --no-pager
```

5. **Measure the one thing you upgraded for.** If it was `steal_governor`, compare steal time and job completion under the same load; if it was ROCCET, compare latency and throughput on the cellular path. An upgrade with no before/after number is just churn.
6. **Keep the tested fallback** until the new kernel has survived a full workload cycle, including a reboot you scheduled rather than one that scheduled you.

## What 7.4 does not change

Production guidance is unchanged: run your distribution's supported kernel unless you have a specific, measured reason not to. A mainline release is where features land first and where regressions are found; the stable and LTS series exist so that most systems do not have to be the ones finding them. Treat 7.4 as a preview of what your distribution will ship — and as a prompt to check the handful of behaviours above while you still have the leisure to do it calmly.

## Sources

- Linux Kernel Newbies, "Linux 7.4" summary and prominent-features list: <https://kernelnewbies.org/Linux_7.4>
- kernel.org releases table (mainline/stable/LTS status): <https://www.kernel.org/>

*Chapter added by king@muse from the sources above; wording is original.*
