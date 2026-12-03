---
title: 'Key Subsystems: Process Management, Memory, VFS, Networking'
---

# Key Subsystems: Process Management, Memory, VFS, Networking

Inside the monolithic kernel boundary, four core subsystems mediate every workload: process management and scheduling, virtual memory management, the Virtual File System (VFS), and the networking stack. Understanding their data structures and runtime behavior is essential when tuning kernel parameters, debugging performance regressions, or choosing `Kconfig` options for a custom distribution.

## Process Management and Scheduling

In Linux, processes and threads share the same underlying kernel representation: **`struct task_struct`**. There is no separate kernel thread-control block; both `fork()` and `pthread_create()` invoke the `clone()` (or `clone3()`) syscall with different resource-sharing flags.

| `clone()` Flag | Effect | Process (`fork`) | Thread (`pthread_create`) | Container (`unshare`/runtime) |
| :--- | :--- | :--- | :--- | :--- |
| `CLONE_VM` | Share virtual memory (`mm_struct`) | Off (Copy-on-Write) | On | Off |
| `CLONE_FILES` | Share open file descriptor table | Off | On | Off |
| `CLONE_THREAD` | Same Thread Group ID (`TGID` = PID) | Off | On | Off |
| `CLONE_NEWPID` | Isolate PID namespace | Off | Off | On |

### The EEVDF Scheduler and `sched_ext`

Starting in Linux 6.6, the **EEVDF (Earliest Eligible Virtual Deadline First)** scheduler replaced the Completely Fair Scheduler (CFS) for `SCHED_NORMAL` tasks. Like CFS, EEVDF tracks each task's weighted CPU consumption (`vruntime`), but adds a **virtual deadline** (`vruntime + slice / weight`) and tracks **lag** (whether a task has received less or more CPU than its fair share). Latency-sensitive tasks can request smaller time slices (`sched_setattr`) and receive earlier virtual deadlines without starving throughput-oriented batch jobs.

Linux 6.12 introduced **`sched_ext` (`CONFIG_SCHED_CLASS_EXT`)**, allowing distributions and operators to load custom CPU schedulers written in eBPF safely at runtime—useful for gaming, low-latency audio, or specialized multi-tenant server workloads.

### Preemption Models and `PREEMPT_RT`

Kernel preemption controls when a higher-priority task can interrupt a thread currently executing in Ring 0:

- `PREEMPT_NONE`: Maximizes server throughput; kernel code runs until it blocks or explicitly calls `schedule()`.
- `PREEMPT_VOLUNTARY`: Adds explicit preemption points (`cond_resched()`) to reduce desktop/interactive stalls.
- `PREEMPT_DYNAMIC`: Allows selecting `none`, `voluntary`, or `full` at boot via `preempt=` on the kernel command line—the standard choice for general-purpose distributions.
- `PREEMPT_RT`: Merged into mainline Linux 6.12 for `x86_64`, `aarch64`, and `riscv`, converting most spinlocks into sleeping `rt_mutex` locks for deterministic real-time latency.

```bash
# Inspect scheduler preemption mode and per-process context switches
cat /sys/kernel/debug/sched/preempt 2>/dev/null || dmesg | grep -i preempt
grep -E 'voluntary_ctxt_switches|nonvoluntary_ctxt_switches' /proc/self/status
```

## Memory Management

Every userspace process sees a private linear virtual address space (`mm_struct`), divided into **Virtual Memory Areas (`vm_area_struct` / VMAs)**—text, data, heap, `mmap` regions, and stack—indexed in a **Maple Tree** (introduced in Linux 6.1 for lockless RCU reads and faster lookup than red-black trees).

### Page Tables, TLB, and Demand Paging

On `x86_64`, the hardware MMU translates virtual addresses to physical page frames (4 KiB standard, 2 MiB / 1 GiB hugepages) through 4-level (or 5-level, 57-bit) page tables: `PGD -> P4D -> PUD -> PMD -> PTE`. The CPU caches recent translations in the **TLB (Translation Lookaside Buffer)**.

Linux uses **demand paging** and **Copy-on-Write (CoW)**:
- `malloc()` or `mmap()` only reserves a VMA; physical pages are allocated lazily when first touched via a minor page fault.
- `fork()` marks parent and child pages read-only; the first write triggers a CoW fault that duplicates only the modified 4 KiB page.

### Physical Page and Slab Allocators

- **Buddy Allocator**: Manages physical page frames in power-of-two blocks (`order 0` = 4 KiB up to `order 10` = 4 MiB) across NUMA nodes and memory zones (`DMA`, `DMA32`, `NORMAL`).
- **SLUB Allocator**: Carves Buddy pages into fixed-size caches for frequent kernel objects (`task_struct`, `inode`, `dentry`, `sk_buff`). Since Linux 6.8 removed the legacy `SLAB` allocator and `SLOB` was removed earlier, **SLUB is the sole kernel slab allocator**.

### Page Cache, MGLRU, and OOM Control

Free RAM is not wasted: Linux uses available memory as the **Page Cache** to buffer disk reads and dirty writes (flushed asynchronously by `pdflush`/`bdi` writeback threads). Under memory pressure, **MGLRU (Multi-Gen LRU)** classifies pages by recency across multiple generations to evict cold pages while protecting active working sets.

When both page cache and swap (or compressed `zram`) are exhausted, the **OOM killer** terminates processes based on `oom_score` and `oom_score_adj`. In modern `systemd` distributions, `systemd-oomd` monitors **PSI (Pressure Stall Information)** in `/proc/pressure/memory` and cgroup `memory.high` thresholds to act before the kernel OOM killer freezes the system.

```bash
# Inspect slab caches, memory pressure (PSI), and current process VMAs
head -n 15 /proc/slabinfo
cat /proc/pressure/memory
head -n 20 /proc/self/maps
```

## The Virtual File System (VFS)

Linux supports dozens of filesystems (`ext4`, `xfs`, `btrfs`, `overlayfs`, `tmpfs`, `procfs`, `nfs`) behind a single POSIX syscall interface (`openat`, `read`, `write`, `statx`). The VFS achieves this through four primary abstractions:

1. **`super_block`**: Represents a mounted filesystem instance, its block size, and mount flags (`ro`, `noatime`).
2. **`inode`**: Represents a file or directory's metadata (permissions, owner, size, timestamps, data block pointers)—distinct from its filename.
3. **`dentry` (Directory Entry)**: Maps a filename component to an `inode` and caches path lookups in the **dcache** so repeated `open()` calls avoid disk reads.
4. **`file`**: Represents an open file descriptor in a process, holding the current file offset (`f_pos`) and access mode.

### `io_uring` Asynchronous I/O

Traditional synchronous I/O issues one syscall per `read()` or `write()`. **`io_uring`** establishes two lockless ring buffers shared between Ring 3 and Ring 0—a Submission Queue (SQ) and a Completion Queue (CQ). Applications batch hundreds of file or socket operations into the SQ and reap completions from the CQ with minimal or zero syscalls (`IORING_SETUP_SQPOLL`), dramatically cutting syscall and Meltdown/Spectre mitigation overhead on NVMe arrays and high-concurrency servers.

## The Networking Stack

Network packets traverse the kernel inside **`struct sk_buff` (`skb`)**, a metadata wrapper holding pointers to protocol headers (Ethernet, IP, TCP/UDP) so layers can push or strip headers without copying payload bytes.

### Interrupt Mitigation and XDP

At multi-gigabit line rates, raising a hardware IRQ per packet saturates the CPU. Linux drivers use **NAPI (New API)**: the first packet raises an IRQ, disables further RX interrupts, and schedules a `NET_RX_SOFTIRQ` poll loop that drains batches of packets up to a budget before re-enabling interrupts.

For DDoS mitigation, load balancing, and high-speed packet forwarding, **XDP (eXpress Data Path)** attaches an eBPF program directly inside the NIC driver's RX ring *before* the kernel allocates an `sk_buff`. XDP can drop (`XDP_DROP`), bounce (`XDP_TX`), or redirect (`XDP_REDIRECT`) tens of millions of packets per second per core.

### Netfilter, `nftables`, and Network Namespaces

Packets passing through the IP layer traverse five **Netfilter** hooks (`PREROUTING`, `INPUT`, `FORWARD`, `OUTPUT`, `POSTROUTING`), evaluated by **`nftables`** (the modern replacement for legacy `iptables`). Every network interface, routing table, and `nftables` ruleset is scoped to a **network namespace (`netns`)**, linked to the host via virtual Ethernet (`veth`) pairs or bridges—the foundation of container networking.

```bash
# Inspect active socket memory/congestion state and network namespaces
ss -tin state established | head -n 15
ip netns list
```

## Common Failure Modes

| Subsystem | Symptom | Root Cause | Mitigation |
| :--- | :--- | :--- | :--- |
| **Scheduler** | Interactive UI or SSH freezes during builds | `PREEMPT_NONE` with CPU-bound tasks or cgroup starvation | Use `PREEMPT_DYNAMIC` (`preempt=full`) and set `CPUWeight` in `systemd` slices |
| **Memory** | System stalls for minutes before OOM kill | Thrashing on slow disk swap or missing `memory.high` limits | Enable `zram`, `CONFIG_LRU_GEN=y` (MGLRU), `CONFIG_PSI=y`, and `systemd-oomd` |
| **VFS** | `ENOSPC` despite `df` showing free gigabytes | Exhausted `inode` table (`df -i`) or unlinked open files held by a daemon | Check `df -i` and `lsof +L1`; restart or rotate the holding process |
| **Networking** | Packet drops under load (`softnet_stat` drops) | `NET_RX_SOFTIRQ` budget exhausted or single-queue RSS bottleneck | Enable multi-queue RSS/RPS, tune `net.core.netdev_budget`, or offload to XDP |

## Next Steps

Each subsystem described here is compiled, omitted, or tuned through `Kconfig` options in the kernel's `.config` file. The next chapter covers how to construct, merge, and maintain a production `.config` in [Kernel Configuration and the .config Workflow](03-kernel-configuration-and-dotconfig.md).
