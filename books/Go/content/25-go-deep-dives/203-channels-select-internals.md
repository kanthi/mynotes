---
title: Channel and Select Internals
---

# Channel and Select Internals

## Overview

Channels are not magic pipes — they are runtime objects (`hchan`) with a lock, optional buffer ring, and wait queues of **sudogs** (goroutine wait records). Select is a careful algorithm over multiple channel operations so that **exactly one** case proceeds (or default).

Usage patterns: [Channel patterns](../11-concurrency-parallelism/41-channel-patterns.md).


## Under the Hood: `runtime.hchan` & Direct Stack Copy

A Go channel is not a kernel pipe—it is a heap-allocated `runtime.hchan` struct guarded by a lightweight runtime mutex (`hchan.lock`), containing a circular ring buffer (`buf`) and two doubly-linked wait queues (`sendq` and `recvq`) of `sudog` nodes.

![Go Channel Internals runtime.hchan](../../images/diagram-go-hchan-internals.svg)

When a sender arrives and a receiver is **already waiting** in `recvq` (which is always the case for unbuffered channels when a receiver arrives first), Go skips the ring buffer entirely and copies the value **directly from the sender's stack into the receiver's stack slot**, then calls `goready()` to mark the receiver runnable.

### How `select` Avoids Deadlocks and Starvation

When you write a `select` across multiple channels, `runtime.selectgo` does three things under the hood:
1. **Randomizes poll order** (Fisher-Yates shuffle) so no ready case starves earlier/later cases.
2. **Locks all involved `hchan`s in ascending pointer-address order** so two goroutines running `select` on `(chA, chB)` and `(chB, chA)` can never AB-BA deadlock.
3. **Registers a `sudog` on every case** if none are ready, calls `gopark()`, and **dequeues all other `sudog`s** the instant one case wakes up.

### Example: Non-Blocking Try-Send & Cancel Race

```go
package main

import "fmt"

func trySend(ch chan<- string, msg string) bool {
	select {
	case ch <- msg:
		return true
	default:
		// Runtime checks ch.qcount == ch.dataqsiz and ch.recvq == nil
		// without parking the goroutine.
		return false
	}
}

func main() {
	ch := make(chan string, 1)
	fmt.Println("first:", trySend(ch, "job-1"))  // true (buffered)
	fmt.Println("second:", trySend(ch, "job-2")) // false (hits default)
	fmt.Println("recv:", <-ch)
}
```

### Unbuffered (`make(chan T)`)

Send and receive must **rendezvous**: sender copies directly into receiver (or vice versa). One side parks on a sudog queue until the other arrives.

### Buffered (`make(chan T, n)`)

Send succeeds without a receiver while `qcount < n`. Receive succeeds without a sender while `qcount > 0`. Still synchronized via the channel lock and happens-before rules.

## Send / Receive Paths

| Situation | Behavior |
|-----------|----------|
| Recv, buffer non-empty | Pop buffer; maybe wake a sender |
| Recv, buffer empty, sender waiting | Direct hand-off |
| Recv, nothing available | Park on `recvq` |
| Send, receiver waiting | Direct hand-off |
| Send, buffer space | Push buffer |
| Send, no space | Park on `sendq` |
| Op on closed | Recv: zero + `ok=false`; Send: **panic** |

```go
v, ok := <-ch // ok false => closed and drained
close(ch)     // idempotent close panics on second close
```

## Select Algorithm (Intuition)

For `select` with multiple cases:

1. Randomize case order (fairness).
2. Probe channels for a case that can proceed **immediately**.
3. If none and there is `default`, take default.
4. Otherwise, enqueue this G on **all** involved channels' wait queues, then park.
5. On wake, dequeue from other channels; complete the winning case only.

Implications:

- There is **no priority** among cases — do not assume left-to-right wins.
- A busy channel can starve another statistically; redesign if fairness is a product requirement.
- `select` with one case ≠ quite the same codegen as bare op, but same semantics.

## Close Semantics

```text
close
  |
  +--> fail future sends (panic)
  +--> wake all recvers (they get zero values)
  +--> drained buffer still readable until empty
```

Only the sender side should close (by convention). Multiple closers require a single closer protocol.

## Common Failure Modes

| Bug | Symptom |
|-----|---------|
| Send on closed | Panic |
| Never closed, receivers blocked | Goroutine leak |
| Unbuffered send without recv | Deadlock |
| Select without default in tight loop | 100% wake churn if misused with timers |
| Timer.C not drained after Stop (older patterns) | Rare wake bugs — prefer `time.After` carefully in loops |

## Cost Model

- Channel ops take a **runtime lock** and may park the G — fine for coordination, expensive as a per-byte I/O bus.
- For huge fan-in of tiny messages, batch or use a shared structure under a mutex (measure).

## Experiment

```bash
go mod init example
go run .
```

```go
package main

import (
	"fmt"
	"time"
)

func main() {
	// Rendezvous
	unbuf := make(chan string)
	go func() {
		unbuf <- "ping"
	}()
	fmt.Println("unbuf", <-unbuf)

	// Buffer absorbs one send
	buf := make(chan int, 1)
	buf <- 1
	fmt.Println("buf", <-buf)

	// Select fairness demo: both cases ready each iteration
	counts := map[string]int{}
	for i := 0; i < 1000; i++ {
		a := make(chan int, 1)
		b := make(chan int, 1)
		a <- 1
		b <- 2
		select {
		case <-a:
			counts["a"]++
		case <-b:
			counts["b"]++
		}
	}
	fmt.Println("select counts", counts)

	// Close
	ch := make(chan int, 2)
	ch <- 7
	close(ch)
	v, ok := <-ch
	fmt.Println("after close", v, ok)
	v, ok = <-ch
	fmt.Println("drained", v, ok)

	// Default non-block
	select {
	case <-time.After(10 * time.Millisecond):
		fmt.Println("timer")
	default:
		fmt.Println("default path")
	}
}
```

**What to notice:** Both `a` and `b` win some iterations — not always `a` first. Closed channel receives are safe; sends would panic.

**Try next:** Deliberately leak a goroutine blocked on send; find it with `//go:debug tracebackancestors=1` or pprof goroutine profile.

## Related

- [Channel patterns](../11-concurrency-parallelism/41-channel-patterns.md)
- [Memory model](202-memory-model-happens-before.md)
