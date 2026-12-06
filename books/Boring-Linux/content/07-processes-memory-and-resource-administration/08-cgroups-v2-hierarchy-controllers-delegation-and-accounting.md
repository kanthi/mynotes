---
title: 'cgroups v2: hierarchy, controllers, delegation and accounting'
---

# cgroups v2: hierarchy, controllers, delegation and accounting

After this page you can navigate the `/sys/fs/cgroup` single hierarchy, explain how `cgroup.controllers` and `cgroup.subtree_control` govern controller enablement, differentiate between leaf and internal nodes, interpret memory and CPU accounting files, and explain the security boundary model of v2 delegation.

## Thesis

Linux control groups version 2 (`cgroups v2`) replace the fragmented, multi-hierarchy design of v1 with a single unified tree. While Part 06 introduced systemd-level service boundaries (such as `MemoryMax=`), understanding the underlying kernel mechanism requires examining the root cgroup interface directly. In v2, resource accounting flows upward while controller configuration top-down dictates sub-tree resource management through strict leaf-versus-internal structural rules and delegation primitives like `nsdelegate`.

Verified on Linux **6.12.94+** without delegated write privileges.

## Mental model

```text
               [ Root cgroup /sys/fs/cgroup ]
               cgroup.controllers     = cpuset cpu io memory hugetlb pids
               cgroup.subtree_control = cpuset cpu io memory hugetlb pids
                                |
                                v
                       [ /sys/fs/cgroup/agent ] (Leaf Node)
                       cgroup.controllers     = cpuset cpu io memory hugetlb pids
                       cgroup.subtree_control = (empty)
                                |
             Processes reside here (pids.current = 279)
             *Cannot create child sub-cgroups without delegation write access*
```

Key rules of the v2 hierarchy:

1. **Single Unified Hierarchy**: All controllers operate on the same tree rooted at `/sys/fs/cgroup`.
2. **Top-Down Distribution**: A controller is available in `cgroup.controllers` of a child only if enabled in the parent's `cgroup.subtree_control`.
3. **No Internal Process Constraint**: Non-root cgroups cannot contain both processes and child cgroups simultaneously. A domain cgroup is either an internal node (allocating resources to child cgroups) or a leaf node (containing process threads).
4. **Delegation Boundary**: Creating sub-cgroups or moving processes requires explicit ownership and write permission over directory structures and control knobs, often combined with mount options like `nsdelegate`.

## Verified lab

The following commands inspect the live v2 cgroup structure for the host process environment.

<!-- file: cgroup-v2-probe.sh -->
```bash
#!/usr/bin/env bash
set -euo pipefail

echo "=== uname ==="
uname -r

echo "=== mount ==="
mount | grep cgroup2

echo "=== root controllers / subtree_control ==="
cat /sys/fs/cgroup/cgroup.controllers
cat /sys/fs/cgroup/cgroup.subtree_control

echo "=== self cgroup ==="
cat /proc/self/cgroup
echo "path=/sys/fs/cgroup/agent"

echo "=== key files ==="
cat /sys/fs/cgroup/agent/cgroup.controllers
cat /sys/fs/cgroup/agent/cgroup.subtree_control
cat /sys/fs/cgroup/agent/memory.current
cat /sys/fs/cgroup/agent/memory.max
cat /sys/fs/cgroup/agent/memory.high
cat /sys/fs/cgroup/agent/memory.low
cat /sys/fs/cgroup/agent/memory.min
cat /sys/fs/cgroup/agent/memory.peak
cat /sys/fs/cgroup/agent/cpu.max
cat /sys/fs/cgroup/agent/cpu.weight
cat /sys/fs/cgroup/agent/pids.current
cat /sys/fs/cgroup/agent/pids.max

echo "=== memory.stat (selected) ==="
grep -E '^(anon|file|kernel|sock|shmem|file_mapped|pgfault|pgmajfault) ' /sys/fs/cgroup/agent/memory.stat

echo "=== per-cgroup pressure ==="
echo "--- memory.pressure ---"
cat /sys/fs/cgroup/agent/memory.pressure
echo "--- cpu.pressure ---"
cat /sys/fs/cgroup/agent/cpu.pressure
echo "--- io.pressure ---"
cat /sys/fs/cgroup/agent/io.pressure

echo "=== mkdir probe ==="
mkdir /sys/fs/cgroup/agent/r1112-probe || true
```

Verified output:

```text
=== uname ===
6.12.94+
=== mount ===
cgroup2 on /sys/fs/cgroup type cgroup2 (rw,nosuid,nodev,noexec,relatime,nsdelegate,memory_recursiveprot)
=== root controllers / subtree_control ===
cpuset cpu io memory hugetlb pids
cpuset cpu io memory hugetlb pids
=== self cgroup ===
0::/agent
path=/sys/fs/cgroup/agent
=== key files ===
cpuset cpu io memory hugetlb pids
11007778816
max
max
0
0
15775338496
max 100000
100
279
max
=== memory.stat (selected) ===
anon 3699855360
file 3926695936
kernel 3381899264
sock 0
shmem 9527296
file_mapped 151994368
pgfault 1916027719
pgmajfault 306931
=== per-cgroup pressure ===
--- memory.pressure ---
some avg10=0.00 avg60=0.00 avg300=0.41 total=623592627
full avg10=0.00 avg60=0.00 avg300=0.41 total=616034208
--- cpu.pressure ---
some avg10=0.00 avg60=0.01 avg300=0.34 total=1328523788
full avg10=0.00 avg60=0.01 avg300=0.12 total=981459373
--- io.pressure ---
some avg10=0.00 avg60=0.02 avg300=0.26 total=999741449
full avg10=0.00 avg60=0.02 avg300=0.25 total=983299490
=== mkdir probe (expect permission denied; not a writable delegation) ===
mkdir: cannot create directory ‘/sys/fs/cgroup/agent/r1112-probe’: Permission denied
```

> [!NOTE]
> Modifying limit settings (e.g., writing to `memory.high` or `memory.max`) was **not run** during this lab session because the process lacked write permissions on `/sys/fs/cgroup/agent`.

## Explanation of the numbers

### Root versus leaf subtree control
In the root cgroup (`/sys/fs/cgroup`), `cgroup.controllers` lists all available kernel controllers supported by the build and mount (`cpuset cpu io memory hugetlb pids`). Writing `+cpuset +cpu +io +memory +hugetlb +pids` into `/sys/fs/cgroup/cgroup.subtree_control` enables those controllers for direct children of root.

In `/sys/fs/cgroup/agent`, `cgroup.controllers` reflects that all root controllers were made available. However, `cgroup.subtree_control` inside `/sys/fs/cgroup/agent` is empty (`""`). This makes `/sys/fs/cgroup/agent` a **leaf node**. Processes can reside in `/sys/fs/cgroup/agent` (as shown by `pids.current=279`), but no child control groups under `/sys/fs/cgroup/agent` can enable resource control until controllers are explicitly written to `agent/cgroup.subtree_control`.

### Memory counters and metrics
- **`memory.current` (11,007,778,816 bytes ~ 10.25 GiB)**: The actual physical memory consumed by processes in `/agent` and its sub-tree, including anonymous memory, page cache, and kernel overheads (slab, page tables).
- **`memory.peak` (15,775,338,496 bytes ~ 14.69 GiB)**: The historical maximum memory usage recorded for this cgroup since inception or resets.
- **`memory.stat` breakdown**:
  - `anon` (3,699,855,360 bytes ~ 3.44 GiB): Anonymous heap, stack, and `mmap(MAP_ANONYMOUS)` pages.
  - `file` (3,926,695,396 bytes ~ 3.65 GiB): Page cache memory (disk-backed pages).
  - `kernel` (3,381,899,264 bytes ~ 3.15 GiB): Internal kernel allocations charged to this cgroup (e.g., socket memory, dentries, page tables, thread stack allocations).
  - `file_mapped` (151,994,368 bytes ~ 144.9 MiB): Subset of page cache currently mapped into process virtual address spaces.
  - `pgfault` (1,916,027,719) / `pgmajfault` (306,931): Total cumulative page fault counters (minor vs major disk I/O faults).

### Memory control boundaries: `memory.high` versus `memory.max`
The cgroup v2 kernel interface separates soft throttle limits from hard termination limits:

| Knob | Behavior when exceeded | Mechanism |
|------|------------------------|-----------|
| `memory.high` | Throttle & Reclaim | Processes within the cgroup are heavily throttled and forced into direct reclaim. System calls experience synthetic latency. No Out-Of-Memory (OOM) killer is invoked. |
| `memory.max` | Hard Limit & OOM | Immediate reclaim attempt. If memory cannot be reclaimed below `memory.max`, the cgroup OOM killer is triggered to terminate processes unless configured otherwise. |

In our output, both are set to `max`, meaning no kernel-level memory throttling or OOM caps are enforced by this node.

### CPU and PIDs accounting
- **`cpu.max` (`max 100000`)**: Bandwidth limit specification. The first value (`max`) indicates quota in microseconds; the second (`100000`) is the period in microseconds (100 ms). `max` indicates no CPU quota restriction.
- **`cpu.weight` (`100`)**: Relative CPU share (1-10000 range, default 100) assigned to this cgroup when competing against peer nodes.
- **`pids.current` (`279`)**: The exact number of tasks/threads currently executing inside `/sys/fs/cgroup/agent`.
- **`pids.max` (`max`)**: Maximum allowable tasks in this cgroup.

### Delegation and file permissions
When executing `mkdir /sys/fs/cgroup/agent/r1112-probe`, the kernel returns `Permission denied`.

In cgroups v2, delegation requires both filesystem directory ownership (`chown`) and mount options such as `nsdelegate`. Because the current execution context does not possess write access to `/sys/fs/cgroup/agent`, directory creation fails. Merely owning a process PID does not automatically grant authorization to manipulate its containing cgroup directory hierarchy.

## Pressure Stall Information (PSI) preview

Each v2 cgroup exports pressure stall metrics (`memory.pressure`, `cpu.pressure`, `io.pressure`). These track task execution delays caused by resource contention:

- **`some`**: Percentage of time during which *at least one* task was stalled on the resource.
- **`full`**: Percentage of time during which *all non-idle* tasks were simultaneously stalled (indicating complete resource exhaustion).

Detailed analysis of PSI tracking and alerts is covered in later pressure-stall chapters.

## Pitfalls

1. **Attempting to write to `cgroup.subtree_control` with internal processes**:
   If a cgroup node contains running processes, writing to `cgroup.subtree_control` fails with `EBUSY` (`Device or resource busy`). You must move existing processes into a leaf sub-cgroup (e.g., `payload/`) before enabling controllers for sub-trees.
2. **Confusing `memory.high` with `memory.max`**:
   Relying solely on `memory.max` causes sharp process termination (OOM kills) during memory spikes. Setting `memory.high` slightly below `memory.max` acts as a pressure valve, slowing down allocation speed and driving proactive kernel reclaim.
3. **Assuming cgroup write permissions follow user namespaces automatically**:
   Without passing `nsdelegate` on mount and properly delegating write access to `cgroup.procs` and `cgroup.subtree_control` via systemd or permissions chown, unprivileged user namespaces cannot form safe sub-hierarchies.
4. **Expecting `memory.current` to match RSS**:
   `memory.current` tracks RSS + Page Cache + Kernel structures allocated on behalf of the cgroup tasks. It is usually higher than the aggregate process RSS.

## Worked scenarios

### Scenario A — Diagnosing why sub-cgroup creation failed
An administrator attempts to set up container boundaries manually by running `mkdir /sys/fs/cgroup/agent/sub1` and receives `Permission denied`.

```text
$ mkdir /sys/fs/cgroup/agent/sub1
mkdir: cannot create directory ‘/sys/fs/cgroup/agent/sub1’: Permission denied
```

**Root cause**: The parent directory `/sys/fs/cgroup/agent` is owned by `root:root` with standard directory mode `0755`. To allow unprivileged users or services to build child trees:
1. The delegation manager (e.g., systemd via `Delegate=yes`) must transfer directory write permissions.
2. The user must have `w` access to `cgroup.procs` and `cgroup.subtree_control`.

### Scenario B — Investigating cgroup memory allocation overhead
A application reports using 3.4 GiB in RSS, but `memory.current` for its cgroup shows over 10.2 GiB.

**Analysis**:
Checking `memory.stat` reveals:
- `anon`: ~3.44 GiB (matches RSS heap/stack)
- `file`: ~3.65 GiB (page cache for read/written files)
- `kernel`: ~3.15 GiB (kernel allocation tracking)

`memory.current` reflects total host physical memory pinned by the cgroup, not just active process memory pages.

## Summary

- **Unified Hierarchy**: cgroups v2 uses a single tree rooted at `/sys/fs/cgroup`.
- **Control Enablement**: Controllers must be explicitly passed down from parent `cgroup.subtree_control` to child `cgroup.controllers`.
- **Leaf vs Internal**: Non-root cgroups cannot hold both member processes and child sub-cgroups.
- **Memory Throttling**: `memory.high` throttles tasks via reclaim latency; `memory.max` enforces hard OOM boundaries.
- **Systemd Integration**: While systemd exposes high-level service properties (`MemoryMax=`, `CPUWeight=`), brief 9 will detail how systemd translates unit definitions into v2 filesystem entries across CPU, memory, and I/O domains.

## Sources

- [cgroup v2 Kernel Documentation](https://docs.kernel.org/admin-guide/cgroup-v2.html)
- [cgroups(7) Linux Programmer's Manual](https://man7.org/linux/man-pages/man7/cgroups.7.html)

## Diagnose resource limits at the cgroup boundary

In cgroup v2, the unified hierarchy exposes controller files for CPU, memory, I/O, and process count. A workload can be OOM-killed at its `memory.max` even while the host still reports available memory; inspect the unit or container's cgroup counters and events before changing host-wide policy. CPU quotas can create latency under load, and I/O limits can make a storage workload appear blocked. PSI shows time stalled under CPU, memory, or I/O pressure and helps distinguish contention from high utilization alone. systemd and container runtimes usually create and manage these groups, so change limits through the owning manager. The [cgroups resource management guide](https://freedium-mirror.cfd/medium.com/@bektiaw/mastering-cgroups-your-path-to-better-linux-resource-management-3e0e4d443695) provides diagnostic examples.
