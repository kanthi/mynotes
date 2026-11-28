---
title: 'Deterministic Simulation Testing in Go'
---

# Deterministic Simulation Testing in Go

## Overview

Traditional unit tests verify happy paths and isolated errors, while integration tests against real sockets and disks fail unpredictably—a 1-in-10,000 election split-brain or un-`fsync`ed crash recovery bug happens once in CI and refuses to reproduce locally.

**Deterministic Simulation Testing (DST)**—pioneered by FoundationDB and TigerBeetle—runs your entire distributed system inside a **single process** driven by **one PRNG seed**, a **virtual clock**, a **fault-injected network**, and a **crashable storage layer**. Simulated hours of packet drops, partitions, and power losses execute in milliseconds, and any failure prints a seed that replays the exact bug 100% of the time.

![Deterministic simulation testing loop with seeded PRNG, virtual clock, fault-injected network and disk, and testing/synctest bridge](../../images/diagram-go-deterministic-simulation-testing.svg)

## The Four Sources of Non-Determinism in Go

Before a simulation can be deterministic, every source of chaos must sit behind an injected interface:

| Non-Deterministic Source | Production Implementation | Deterministic Simulation Replacement |
|--------------------------|---------------------------|--------------------------------------|
| **Wall clock & timers** | `time.Now()`, `time.After()` | `SimClock` (or `testing/synctest` bubble fake clock) |
| **Randomness (jitter, election timeouts)** | Global `rand` / `crypto/rand` | Explicitly passed `*rand.Rand` (`rand.NewPCG(s1, s2)`) |
| **Network I/O** | Real TCP/UDP sockets | In-memory `FaultNet` (drops, reordering, asymmetric partitions) |
| **Disk durability** | `os.File` + kernel page cache | `CrashDisk` (buffers dirty writes until `Sync()`, drops dirty pages on `Crash()`) |
| **Go `map` iteration** | Randomized hash seed per loop | Sort keys (`slices.Sort(maps.Keys(m))`) before sending RPCs or mutating state |

> [!CAUTION]
> Go deliberately randomizes `for k, v := range m` iteration order. If a simulated node iterates a map of peers and calls `rng.IntN(...)` or sends messages inside the loop, two runs with the same PRNG seed will diverge immediately unless you sort map keys first.

## Complete Runnable Simulation Harness in Go

The code below builds a self-contained simulation harness (`SimClock`, `FaultNet`, `CrashDisk`) and exercises a replicated lease/append protocol under packet drops, partitions, and un-`fsync`ed node crashes driven by a single `math/rand/v2` seed:

```go
package dst

import (
	"errors"
	"math/rand/v2"
	"slices"
	"sync"
	"time"
)

// SimClock provides deterministic virtual time without sleeping wall-clock milliseconds.
type SimClock struct {
	mu  sync.Mutex
	now time.Time
}

func NewSimClock(start time.Time) *SimClock {
	return &SimClock{now: start}
}

func (c *SimClock) Now() time.Time {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.now
}

func (c *SimClock) Advance(d time.Duration) {
	c.mu.Lock()
	c.now = c.now.Add(d)
	c.mu.Unlock()
}

// Packet models a delayed, reorderable network message.
type Packet struct {
	From      string
	To        string
	DeliverAt time.Time
	Payload   []byte
}

// FaultNet simulates packet drops, network partitions, and bounded delivery jitter.
type FaultNet struct {
	rng         *rand.Rand
	clock       *SimClock
	dropRate    float64
	maxJitter   time.Duration
	partitioned map[[2]string]bool
	queue       []Packet
}

func NewFaultNet(rng *rand.Rand, clock *SimClock, dropRate float64, maxJitter time.Duration) *FaultNet {
	return &FaultNet{
		rng:         rng,
		clock:       clock,
		dropRate:    dropRate,
		maxJitter:   maxJitter,
		partitioned: make(map[[2]string]bool),
	}
}

func (n *FaultNet) Partition(a, b string) { n.partitioned[[2]string{a, b}] = true }
func (n *FaultNet) Heal(a, b string)      { delete(n.partitioned, [2]string{a, b}) }

func (n *FaultNet) Send(from, to string, payload []byte) {
	if n.partitioned[[2]string{from, to}] {
		return // Dropped by partition.
	}
	if n.rng.Float64() < n.dropRate {
		return // Random packet loss.
	}
	delay := time.Duration(n.rng.Int64N(int64(n.maxJitter) + 1))
	n.queue = append(n.queue, Packet{
		From:      from,
		To:        to,
		DeliverAt: n.clock.Now().Add(delay),
		Payload:   slices.Clone(payload),
	})
}

// DrainDue delivers all packets ready at clock.Now() in deterministic timestamp order.
func (n *FaultNet) DrainDue() []Packet {
	now := n.clock.Now()
	slices.SortStableFunc(n.queue, func(a, b Packet) int {
		return a.DeliverAt.Compare(b.DeliverAt)
	})
	var due []Packet
	keep := n.queue[:0]
	for _, p := range n.queue {
		if !p.DeliverAt.After(now) {
			due = append(due, p)
		} else {
			keep = append(keep, p)
		}
	}
	n.queue = keep
	return due
}

// CrashDisk models volatile buffered writes vs. fsync-durable state.
type CrashDisk struct {
	durable []byte
	dirty   []byte
	crashed bool
}

var ErrDiskCrashed = errors.New("simulated power loss")

func (d *CrashDisk) Write(p []byte) error {
	if d.crashed {
		return ErrDiskCrashed
	}
	d.dirty = append(d.dirty, p...)
	return nil
}

func (d *CrashDisk) Sync() error {
	if d.crashed {
		return ErrDiskCrashed
	}
	d.durable = append(d.durable, d.dirty...)
	d.dirty = d.dirty[:0]
	return nil
}

// Crash drops all un-synced dirty bytes, simulating sudden power loss.
func (d *CrashDisk) Crash() {
	d.dirty = nil
	d.crashed = true
}

func (d *CrashDisk) Reboot() []byte {
	d.crashed = false
	return slices.Clone(d.durable)
}
```

Notice how `DrainDue` sorts packets with `slices.SortStableFunc` rather than pulling randomly from channels. Given the same `(seed1, seed2)` in `rand.NewPCG(seed1, seed2)`, every packet delay, drop, partition, and crash happens on the exact same virtual nanosecond.

## Bridging DST with `testing/synctest` Bubbles

When your system uses real goroutines, channels, and `time.NewTimer` / `context.WithTimeout` (for example a Raft election loop or a hedged RPC client), you do not have to rewrite `select` loops onto a manual step function. Run the cluster inside a **`testing/synctest`** bubble:

1. `synctest.Test(t, func(t *testing.T) { ... })` gives all goroutines in the bubble a shared fake clock and tracks durable blocking.
2. When every goroutine is waiting on in-bubble channels, timers, or `sync` primitives, `synctest` advances the fake clock to the next timer deadline automatically—zero `time.Sleep` wall-clock delay.
3. Combine `synctest` with a seeded `rand.NewPCG(s1, s2)` fault injector inside in-memory message channels so you get **both** real goroutine concurrency and reproducible fault injection.

```go
package dst

import (
	"context"
	"math/rand/v2"
	"testing"
	"testing/synctest"
	"time"
)

func TestRetryLoopWithSynctestAndSeededFaults(t *testing.T) {
	const s1, s2 = 42, 99
	synctest.Test(t, func(t *testing.T) {
		rng := rand.New(rand.NewPCG(s1, s2))

		ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
		defer cancel()

		var attempts int
		var ok bool
		for attempts < 10 {
			attempts++
			if rng.Float64() >= 0.65 { // Simulated 65% failure rate.
				ok = true
				break
			}
			select {
			case <-ctx.Done():
				t.Fatalf("seed=(%d,%d) timed out after %d attempts", s1, s2, attempts)
			case <-time.After(200 * time.Millisecond): // Fake clock advances instantly!
			}
		}
		if !ok {
			t.Fatalf("seed=(%d,%d) exhausted attempts", s1, s2)
		}
	})
}
```

> [!WARNING]
> Inside a `testing/synctest` bubble, real network sockets (`net.Listen`), OS files, and mutexes shared with goroutines outside the bubble are **not durably blocking**. Keep simulated transports and storage strictly in memory inside the bubble so `synctest` can detect settlement reliably.

## Seed Sweeps, Property Invariants & Crash Testing

Always structure simulation tests to assert **invariants across many seeds** and print the failing seed immediately so you can pin it as a regression test:

```go
package dst

import (
	"bytes"
	"math/rand/v2"
	"testing"
	"time"
)

func TestCrashDiskAndFaultNet_DeterministicSeeds(t *testing.T) {
	for seed := uint64(1); seed <= 50; seed++ {
		runOnce := func(s uint64) ([]byte, int) {
			rng := rand.New(rand.NewPCG(s, s^0x9e3779b97f4a7c15))
			clk := NewSimClock(time.Unix(1_700_000_000, 0))
			net := NewFaultNet(rng, clk, 0.25, 25*time.Millisecond)
			disk := &CrashDisk{}

			delivered := 0
			for step := range 40 {
				if step == 15 {
					net.Partition("n1", "n2")
				}
				if step == 25 {
					net.Heal("n1", "n2")
				}
				net.Send("n1", "n2", []byte("entry"))
				if err := disk.Write([]byte("x")); err == nil && rng.IntN(3) == 0 {
					_ = disk.Sync()
				}
				if step == 20 {
					disk.Crash()
					_ = disk.Reboot()
				}
				clk.Advance(10 * time.Millisecond)
				delivered += len(net.DrainDue())
			}
			return disk.Reboot(), delivered
		}

		bufA, delivA := runOnce(seed)
		bufB, delivB := runOnce(seed)
		if !bytes.Equal(bufA, bufB) || delivA != delivB {
			t.Fatalf("seed %d was non-deterministic: (%d,%d) vs (%d,%d)",
				seed, len(bufA), delivA, len(bufB), delivB)
		}
	}
}
```

You can also hook `FuzzSim(f *testing.F)` directly into your harness: let Go's coverage-guided fuzzer mutate `(seed1, seed2)` and schedule parameters, then minimize any crashing seed into a permanent unit test case.

## Production Checklist

- [ ] Domain state machines receive `Clock`, `*rand.Rand`, `Net`, and `Storage` via explicit interfaces.
- [ ] All map iterations that drive RPCs, disk writes, or PRNG draws sort keys first.
- [ ] Every simulation failure logs the exact `(seed1, seed2)` pair for instant local replay.
- [ ] Crash tests verify that un-`Sync`ed writes can be lost without corrupting committed state.
- [ ] `testing/synctest` simulations never block on real OS sockets or external goroutines.

## Related Chapters

- [159. Raft Consensus, Custom Binary Wire Protocols, and High-Throughput RPC](159-raft-consensus-wire-protocols-rpc.md)
- [223. `testing/synctest`: Bubbles, Durable Blocks, Fake Time](../25-go-deep-dives/223-testing-synctest-bubbles.md)
- [260. Testing Concurrent Code](../10-concurrency-ground-up/260-testing-concurrent-code.md)
