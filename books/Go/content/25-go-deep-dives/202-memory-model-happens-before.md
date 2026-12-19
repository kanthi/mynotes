---
title: Memory Model and Happens-Before
---

# Memory Model and Happens-Before

## Overview

Go's memory model answers: **when is a write in goroutine A guaranteed visible to a read in goroutine B?** Without a *happens-before* edge, "it works on my machine" is data-race undefined behavior — even if the race detector is quiet today under lucky scheduling.

Reference: [Go Memory Model](https://go.dev/ref/mem) (normative).


## Under the Hood: Happens-Before vs. Store Buffers

Modern CPUs do not write directly to main RAM on every assignment; they buffer stores in per-core **store buffers** and reorder independent loads/stores. On top of that, the Go compiler hoists loop-invariant reads into registers. A **happens-before** edge is the contract that emits the memory barriers (`LOCK` / `DMB` / acquire-release) and compiler fences needed so Goroutine B sees Goroutine A's writes.

![Go Memory Model happens-before vs data race](../../images/diagram-go-happens-before.svg)

Without a happens-before edge, `ready == true` can be visible to Core 1 while `data` is still `0` in Core 0's store buffer—or Core 1's loop `for !ready {}` can be compiled into an infinite `if !ready { for {} }`.

### Example: Lock-Free Config Publish with `atomic.Pointer`

`atomic.Pointer[T]` gives you a clean happens-before edge (`Store` → `Load`) for read-heavy shared state without a mutex on the read path:

```go
package main

import (
	"fmt"
	"sync"
	"sync/atomic"
)

type Config struct {
	MaxRetries int
	Endpoint   string
}

func main() {
	var cfg atomic.Pointer[Config]
	cfg.Store(&Config{MaxRetries: 2, Endpoint: "https://v1.internal"})

	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		// Happens-before edge: if Load observes the new pointer,
		// all fields initialized before Store are guaranteed visible.
		snap := cfg.Load()
		fmt.Printf("worker sees retries=%d endpoint=%s\n", snap.MaxRetries, snap.Endpoint)
	}()

	cfg.Store(&Config{MaxRetries: 5, Endpoint: "https://v2.internal"})
	wg.Wait()
}
```

## Data Race Definition

A **data race** is concurrent access to a variable where at least one access is a write and the accesses are not synchronized by the memory model.

```bash
go test -race ./...
go run -race .
```

If `-race` fires, fix synchronization. Do not "make it volatile" by folklore.

## Happens-Before (Core Edges)

Informally, if event X *happens before* Y, then Y sees all effects of X.

Important edges:

| Edge | Guarantee |
|------|-----------|
| Program order in one G | Earlier statements HB later (single goroutine) |
| `go` statement | Start of new G happens after the `go` statement executes |
| Channel send → receive | Send HB corresponding receive completion |
| Channel close → receive zero | Close HB receive that sees closed |
| `Mutex` unlock → later lock | Unlock HB subsequent Lock acquisition |
| `RWMutex` | Analogous rules for RLock/RUnlock |
| `sync.Once` | `Do` completion HB later `Do` returns |
| `sync.WaitGroup` | `Done` HB `Wait` return after counter hits 0 |
| Atomic ops | Synchronizing atomics establish order per model |

If you share memory, you almost always want one of: **mutex**, **channel ownership transfer**, or **atomic** with a clear protocol.

## Incorrect: Sharing Without Sync

```go
// DATA RACE
var a int
go func() { a = 1 }()
fmt.Println(a) // may print 0 forever, or 1, or worse under compiler reordering assumptions
```

## Correct Patterns

### Mutex

```go
var mu sync.Mutex
var a int

// writer
mu.Lock()
a = 1
mu.Unlock()

// reader
mu.Lock()
v := a
mu.Unlock()
```

Unlock *happens before* the next Lock; reader sees the write.

### Channel hand-off (share by communicating)

```go
ch := make(chan int, 1)
go func() { ch <- 1 }()
v := <-ch // receive happens after send; sees 1
```

### Atomic flag

```go
var ready atomic.Bool
var data int

// producer
data = 42
ready.Store(true) // release-style in practice for this pattern

// consumer
if ready.Load() {
	_ = data // safe if this is the only protocol and documented
}
```

Prefer mutexes for multi-field invariants; atomics for counters/flags with simple protocols.

## Init and Package-Level

All package `init` functions and variable initialization complete before `main` starts. Within a package, initialization order is constrained by dependency; across packages, import graph order applies. Do not rely on init order for subtle cross-package races — make dependencies explicit.

## Compiler and Hardware Reordering

Without synchronization, compilers and CPUs may reorder memory operations. The memory model is the contract that remains true; your mental model of "statements run in source order across cores" is false.

## Experiment

```bash
go mod init example
go run -race .
```

```go
package main

import (
	"fmt"
	"sync"
)

func racy() int {
	var a int
	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		a = 1
	}()
	v := a // race with write
	wg.Wait()
	return v
}

func synced() int {
	var mu sync.Mutex
	var a int
	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		mu.Lock()
		a = 1
		mu.Unlock()
	}()
	wg.Wait()
	mu.Lock()
	v := a
	mu.Unlock()
	return v
}

func main() {
	fmt.Println("synced", synced())
	// Uncomment to see race detector:
	// fmt.Println("racy", racy())
	_ = racy
}
```

**What to notice:** `-race` instruments memory accesses; fixed code establishes unlock→lock or wait→read edges.

**Try next:** Build a single-producer single-consumer ring with atomics only; then rewrite with a buffered channel and compare clarity.

## Related

- [Synchronization](../11-concurrency-parallelism/42-synchronization.md)
- [sync/atomic stdlib](../07-stdlib/989-sync-atomic-stdlib.md)
