---
title: Scheduler Deep Dive (GMP)
---

# Scheduler Deep Dive (GMP)

## Overview

If you spawn 100,000 OS threads, the kernel spends more time saving registers, flushing TLBs, and walking multi-megabyte thread stacks than running your code. Go avoids that by running its own user-space scheduler inside the binary: it multiplexes hundreds of thousands of **goroutines (G)** onto a small pool of OS **threads (M)** using **logical processors (P)**.

> Diagram-rich companion series: [Internals for Interns — The Scheduler](https://internals-for-interns.com/posts/go-runtime-scheduler/).

![GMP overview](assets/gmp-overview.svg)

| Entity | What it is | Key cost / limit |
|---|---|---|
| **G** (Goroutine) | User-space execution unit (stack + PC + state) | Starts at **2 KB** stack; grows/shrinks dynamically |
| **M** (Machine) | OS thread managed by the kernel | Heavy (~1–8 MB kernel/OS stack + kernel context switch) |
| **P** (Processor) | User-space scheduling context (`runq`, `mcache`, `runnext`) | Count = `GOMAXPROCS`; **only an M bound to a P** runs Go code |

## Under the Hood: Multiplexing & Syscall Hand-Off

When a goroutine runs, it executes on an OS thread **M** that holds a logical processor **P**. If that goroutine makes a blocking syscall (for example, a synchronous file read or cgo call), the OS parks **M** in the kernel. Rather than letting the other goroutines queued on **P** stall behind it, Go’s `sysmon` / hand-off mechanism detaches **P** from the blocked **M** and binds it to another idle (or newly spawned) **M** so the remaining queue keeps moving.

![Go GMP M:N multiplexing and syscall hand-off](../../images/diagram-go-gmp-multiplexing.svg)

Meanwhile, goroutines waiting on channels, mutexes, timers, or network I/O (**netpoll**) sit off-CPU in wait queues—consuming **zero** OS threads until `goready()` pushes them back onto a **P**’s run queue.

## Lifecycle of a Goroutine (G)

Spawning a goroutine with `go f()` does not allocate a fresh OS thread or even always hit the heap allocator. Finished goroutines return their `g` struct and 2 KB stack to **P**’s free list so the next `go f()` can reuse them immediately.

![Goroutine G lifecycle state machine](../../images/diagram-go-g-lifecycle.svg)

1. **`go f()`**: Pulls a recycled `g` from `P`'s free list (or allocates one), sets it **Runnable**, and places it in `P`'s `runnext` slot or local run queue.
2. **`schedule()`**: A bound `M+P` picks the next **Runnable** `G` and transitions it to **Running**.
3. **`gopark()` / `goready()`**: Channel/mutex/netpoll waits park the `G` into **Waiting** (releasing `M+P` immediately); an unblocking event marks it **Runnable** again.
4. **Syscall**: `entersyscall()` detaches `P` if the call blocks; `exitsyscall()` tries to reacquire a `P` or parks `G` as **Runnable** on the global queue.
5. **`goexit()`**: Returns the `G` to **Dead** (free list) for reuse.

## Core Loop (Mental Model)

![Go Runtime GMP Scheduler and Work Stealing](../../images/diagram-go-gmp-work-stealing.svg)

1. Each P has a **local run queue** (cheap, no global lock).
2. Overflow / balancing uses a **global run queue**.
3. Idle Ps **work-steal** from other Ps' local queues.
4. Network poller and timers inject runnable Gs.

## GOMAXPROCS

```go
runtime.GOMAXPROCS(0) // current setting
```

- Defaults to number of CPU cores (cgroup-aware on Linux in modern Go).
- Caps how many Gs run **Go code** in parallel (approx. number of Ps).
- Does **not** cap total goroutines or OS threads (threads can grow for syscalls).

Under a CPU quota (K8s), a wrong `GOMAXPROCS` causes either under-utilization or thrashing. Prefer auto-detection or set from cgroup limits intentionally.

## Preemption

Modern Go can preempt long-running Gs (async preemption) so a tight loop without function calls is less likely to starve the GC or other Gs. Still:

- Avoid owning a P forever with non-cooperative C code via cgo without care.
- `runtime.Gosched()` yields voluntarily — rare need if profiles do not show unfairness.

## Hand-off and Syscalls

When a G enters a syscall:

1. M may release its P so another M can run other Gs.
2. On return, M tries to reacquire a P; if none free, G goes runnable and M may park.

This is why blocking syscalls ≠ "all Go freezes," but **too many** blocking syscalls create many Ms and scheduler overhead.

## Scheduling Latency Signals

| Signal | Tool | Meaning |
|--------|------|---------|
| High `runtime.schedule` / `findrunnable` | CPU pprof | Scheduler overhead, not enough real work |
| Runnable Gs queueing | `go tool trace` | Over-subscription or lock/chan contention |
| Idle Ps + runnable Gs | trace | Load imbalance / GC / netpoll delays |
| Threads >> GOMAXPROCS | `runtime.NumCgoCall` / OS metrics | Syscall or cgo heavy |

## Design Rules From GMP

1. **Bound concurrency at the entrance** (semaphores, worker pools) — Gs are cheap, not free.
2. **Prefer non-blocking design at boundaries** — give every wait a context deadline.
3. **Match fan-out to Ps for CPU work** — `GOMAXPROCS` workers for pure CPU; more for I/O-bound wait.
4. **Measure under the real quota** — laptop cores ≠ pod millicores.

## Experiment

```bash
go mod init example
GOMAXPROCS=1 go run .
GOMAXPROCS=4 go run .
```

```go
package main

import (
	"fmt"
	"runtime"
	"sync"
	"time"
)

func burn(d time.Duration) {
	end := time.Now().Add(d)
	for time.Now().Before(end) {
		// busy spin
	}
}

func main() {
	fmt.Println("GOMAXPROCS", runtime.GOMAXPROCS(0))
	var wg sync.WaitGroup
	start := time.Now()
	n := 4
	for i := 0; i < n; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			burn(200 * time.Millisecond)
		}()
	}
	wg.Wait()
	fmt.Println("elapsed", time.Since(start))
}
```

**What to notice:** With `GOMAXPROCS=1`, four 200ms CPU burns serialize (~800ms). With 4, they overlap (~200ms). I/O-bound work would not scale the same way.

**Try next:** Capture `go tool trace` around a server under load; find "Proc start/stop" and long stretches where Gs are runnable but not running.

## Related

- [Concurrency basics](../11-concurrency-parallelism/40-concurrency-basics.md)
- [Contention tuning](../24-performance-engineering/183-contention-concurrency-tuning.md)
