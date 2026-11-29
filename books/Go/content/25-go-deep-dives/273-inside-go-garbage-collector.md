---
title: "273. Inside Go's Garbage Collector: Pauses, Costs, and Low-GC Code"
---

# Inside Go's Garbage Collector: Pauses, Costs, and Low-GC Code

You still hear engineers claim that Go suffers from unpredictable garbage-collection pauses—a talking point often raised when comparing Go against Rust or C++ for low-latency services. Yet Go 1.5 (released in August 2015) replaced the old stop-the-world collector with a concurrent tri-color mark-and-sweep design that pushed typical stop-the-world (STW) pauses below a millisecond.

So why does GC overhead still matter in production Go services? Because **STW pause time is only one line item in the bill**. Even when pauses are sub-millisecond, a concurrent collector still consumes CPU cores, forces fast-allocating goroutines to do marking work on the request path, instruments pointer writes, and holds extra heap headroom. Understanding how Go's collector works—and how to measure and reduce its workload—lets you keep both latency and resource usage predictable.

## Why Automatic Memory Management Exists

Every program allocates dynamic memory and must eventually reclaim it. In manual memory-management languages like C, the developer pairs every allocation (`malloc`/`calloc`) with an explicit `free`. That model gives complete control, but at scale human error produces classic failure modes:

- **Memory leaks:** forgetting to release memory on early returns or error branches.
- **Use-after-free & dangling pointers:** holding a pointer to memory that was already freed or reallocated, leading to silent corruption or security vulnerabilities.
- **Double-free:** releasing the same block twice and corrupting the allocator's metadata.

A garbage collector eliminates these classes of bugs by tracking **reachability**. Starting from a set of **roots**—global variables, active goroutine stacks, and CPU registers—the runtime walks every reachable pointer chain. Anything reachable from a root is *live*; everything else is unreachable garbage and can be reclaimed.

Common collection strategies sit along a few well-known designs:

- **Mark-and-sweep:** mark all reachable objects, then reclaim unmarked slots.
- **Reference counting:** maintain a counter on each object and reclaim it immediately when the count hits zero (struggles with reference cycles without a backup collector).
- **Generational collection:** separate short-lived young objects from long-lived old objects so the collector scans the young area frequently and the old area rarely.
- **Concurrent tri-color marking:** trace the object graph alongside running application threads so the program rarely stops.

## The Memory Management Spectrum: C/C++, JVM, and Go

Go's collector makes the most sense when viewed between two opposite design philosophies: zero-runtime manual control (C/C++) and throughput-maximizing virtual-machine collectors (Java/JVM).

### Manual Control and RAII (C/C++)

C and C++ run no background collector, so there is no hidden CPU tax or surprise sweep cycle. Modern C++ pairs manual ownership with **RAII (Resource Acquisition Is Initialization)**: tying resource cleanup to an object's lexical scope so its destructor runs deterministically the moment the scope exits—even if an exception unwinds the stack.

```cpp
class NetworkNamespace {
public:
    explicit NetworkNamespace(pid_t pid) : pid_(pid) {
        hostVeth_ = "veth0_" + std::to_string(pid);
        peerVeth_ = "veth1";
        bridge_   = "br_" + std::to_string(pid);
    }

    // Runs deterministically when the object leaves scope — no GC required.
    ~NetworkNamespace() { teardown(); }

private:
    void teardown();
    pid_t pid_;
    std::string hostVeth_, peerVeth_, bridge_;
};
```

That predictability is why C and C++ dominate kernels, embedded firmware, and game engines. The trade-off is programmer burden: lifetime bugs remain possible whenever raw pointers outlive their owners.

### Generational, Throughput-Oriented VMs (Java/JVM)

JVM collectors historically optimized for **throughput**—maximizing the percentage of wall-clock time spent running application code rather than GC. If a process spends 95 seconds doing business logic and 5 seconds collecting over a 100-second window, throughput is 95%; if GC consumes 20 seconds, throughput drops to 80%.

To keep throughput high on massive heaps, JVM collectors rely on the **generational hypothesis**: most objects die shortly after allocation. Splitting the heap into a **Young Generation** (collected often) and an **Old Generation** (collected rarely) avoids repeatedly scanning long-lived caches. Modern collectors like G1, Shenandoah, and ZGC also perform concurrent work in incremental regions to curb long pauses. The costs are operational and structural: dozens of tuning flags, extra memory headroom, and per-object metadata headers that bloat small structs compared to flat C layouts.

### Go's Middle Path: Latency-First Simplicity

Go's designers deliberately traded a modest slice of peak throughput to keep **tail latency (p99/p999)** tight and operations boring. For an HTTP API, RPC service, or infrastructure daemon, serving 5% fewer requests per minute with `<1 ms` pauses is almost always preferable to higher average throughput punctuated by 50–100 ms stalls.

Five architectural choices define Go's approach:

1. **Low latency over raw throughput:** short, predictable pauses take priority.
2. **Minimal tuning surface:** two knobs—`GOGC` and `GOMEMLIMIT`—cover almost every production deployment.
3. **Concurrent mark-and-sweep:** marking and sweeping run alongside goroutines.
4. **Non-moving collector:** Go does not relocate heap objects to compact memory, avoiding pointer-rewriting complexity at the cost of some fragmentation.
5. **Aggressive stack allocation via escape analysis:** Go starts every goroutine with a tiny stack (~2 KiB) that grows and shrinks dynamically, and the compiler keeps every value it can prove does not outlive its function frame on the stack. Because stack frames are reclaimed automatically on function return, escape analysis shrinks the heap collector's workload before GC even runs.

| Dimension | C / C++ | Java / JVM | Go |
|-----------|---------|------------|----|
| Memory management | Programmer (manual / RAII) | Heavy runtime GC | Lightweight runtime GC |
| Tuning surface | N/A | Dozens of flags | 1–2 knobs (`GOGC`, `GOMEMLIMIT`) |
| Primary priority | Predictable zero-overhead | Throughput-first (historically) | Latency-first (p99/p999) |
| Memory safety | None (manual lifetime) | Full | Full |
| Compaction | N/A | Yes (moves objects) | No (non-moving) |
| Typical workloads | Kernels, embedded, games | Large-heap enterprise & batch | Networked services, CLIs, infra |

## Inside Go's Concurrent Tri-Color Architecture

Go splits memory into **stacks** (one per goroutine, fast LIFO frame allocation, no GC needed) and the **heap** (dynamic lifetime for values that escape their creating function). Only the heap is managed by the garbage collector.

Go's collector is a **concurrent tri-color mark-and-sweep** collector coordinated by a **pacer**:

- **Concurrent:** most marking and sweeping runs in background goroutines while your application goroutines (the *mutators*) continue executing.
- **Tri-color marking:** every heap object is conceptually colored **White**, **Grey**, or **Black**:
  - **White:** not yet visited by the collector; any object still white when marking finishes is unreachable garbage.
  - **Grey:** discovered as reachable, queued in a worklist, but its outgoing pointers have not yet been scanned.
  - **Black:** discovered and all immediate child pointers have been shaded grey; guaranteed to survive the current cycle.
- **Mark & Sweep:** marking traces from roots until no grey objects remain; sweeping then reclaims all remaining white slots incrementally in the background.
- **Pacer:** the control loop that decides when to start a cycle, how much background CPU to spend marking, and whether fast-allocating mutators must pause to assist.

![Tri-color marking progression and how the write barrier prevents the lost-object bug](../../images/diagram-go-gc-tricolor-barrier.svg)

### Why Concurrency Requires a Write Barrier

If the application paused completely during marking, tri-color traversal would be trivial. Because mutator goroutines keep rewiring pointers *while* the collector scans, a dangerous race can occur—known as the **lost-object (or hiding) bug**:

1. Object `A` is **Black** (already scanned), object `C` is **Grey** (holding a pointer to `B`), and object `B` is **White** (not yet visited).
2. The mutator executes `A.field = B`, creating a direct **Black → White** pointer.
3. The mutator then executes `C.field = nil`, severing the only remaining path to `B` from a Grey object.

Because `A` is already Black, the collector will never scan `A` again. When marking finishes, `B` is still White and gets swept—even though `A.field` still points to it. In a memory-safe language, reclaiming a live object is catastrophic.

To preserve the tri-color invariant, the Go compiler inserts a **write barrier** on heap pointer stores whenever a GC cycle is active. Instead of emitting a raw memory store for `A.field = B`, the compiled code routes through a runtime check conceptually equivalent to:

```go
// Conceptual model of Go's write barrier during an active mark phase.
func writePointer(slot *unsafe.Pointer, ptr unsafe.Pointer) {
	if writeBarrierEnabled {
		// Shade the referenced object grey so the collector will scan it
		// even if it is being attached to an already-black parent.
		shade(ptr)
	}
	*slot = ptr
}
```

> [!NOTE]
> Go's actual runtime uses a *hybrid write barrier* (introduced in Go 1.8) that shades both the overwritten old pointer and the newly written pointer in specific cases, eliminating the need to re-scan goroutine stacks during mark termination. See [Write Barriers and Mark Assist](255-write-barrier-mark-assist.md) for deeper runtime details.

## Pacing, Triggers, and Memory Limits

Go's garbage collector does not run on a fixed wall-clock timer (apart from a 2-minute idle fallback). Instead, the **pacer** triggers collection dynamically as heap usage approaches a computed target.

### The Ratio Target (`GOGC`)

At the end of every cycle, the runtime records the size of the live heap (`heapMarked`) and calculates the next heap target:

```text
target = heapMarked + heapMarked * (GOGC / 100)
```

- **`GOGC=100` (default):** lets the heap roughly **2x** (`4 MiB` live → `8 MiB` target) before completing the next cycle.
- **`GOGC=50`:** tighter `1.5x` target—lower peak memory, more frequent GC cycles, higher CPU cost.
- **`GOGC=200`:** looser `3x` target—fewer GC cycles, lower CPU overhead, more RAM required.
- **`GOGC=off`:** disables the ratio trigger completely (only `GOMEMLIMIT`, if set, will trigger GC).

### The Soft Memory Ceiling (`GOMEMLIMIT`)

A pure ratio target has a classic container blind spot: it knows nothing about your pod's actual RAM limit. If a container has a `512 MiB` memory limit and a traffic burst pushes the live heap from `50 MiB` to `300 MiB`, `GOGC=100` happily sets the next target to `600 MiB`—getting the process OOM-killed by the kernel before Go's GC even finishes reacting.

Introduced in Go 1.19, **`GOMEMLIMIT`** (via environment variable or `runtime/debug.SetMemoryLimit`) gives the pacer an absolute soft ceiling in bytes. As total Go-managed memory approaches `GOMEMLIMIT`, the runtime runs GC more aggressively even if the `GOGC` doubling target has not been reached.

```bash
# Common container setup: leave ~10–15% headroom below a 512 MiB cgroup limit
GOMEMLIMIT=450MiB GOGC=100 ./myservice
```

> [!WARNING]
> `GOMEMLIMIT` is a **soft** limit, not a magic OOM shield. If your actual *live* heap stays pinned right at `GOMEMLIMIT`, the collector will run back-to-back cycles (GC thrashing) to defend the cap, burning CPU without being able to free live data. Always leave headroom above your steady-state live set.

![Go GC pacing cycle, GOGC/GOMEMLIMIT targets, and the 25% CPU + mark assist trade-off](../../images/diagram-go-gc-pacing-gctrace.svg)

## The Real Costs of Go's GC (Beyond Stop-the-World)

Even with sub-millisecond STW pauses, GC overhead shows up in six concrete ways:

1. **The ~25% background CPU budget:** During an active mark phase, the pacer aims to dedicate roughly 25% of `GOMAXPROCS` to background mark workers. On an 8-core machine (`GOMAXPROCS=8`), 6 cores serve application work while 2 cores trace the object graph—a temporary ~25% throughput dip during every cycle.
2. **Mark assist on the request path:** If your goroutines allocate faster than background workers can scan, the pacer refuses to let the heap run away. Instead, it charges the allocating goroutine *assist debt* and forces it to pause and scan grey objects before its `malloc` returns. This directly inflates request latency.
3. **Write-barrier tax on pointer mutations:** Every heap pointer store during an active cycle executes extra barrier bookkeeping. Pointer-heavy structures (`[]*Record`, linked lists, deep trees) pay this tax repeatedly, whereas flat value slices (`[]Record`) avoid it.
4. **Memory headroom beyond live data:** Under `GOGC=100`, Go intentionally lets the heap grow to ~2x the live set between cycles to keep CPU overhead low.
5. **Scan cost scales with pointer count, not byte count:** Marking traces *pointers*, not raw bytes. A `1 GiB` heap of large `[]byte` buffers scans almost instantaneously because the runtime knows byte slices contain no pointers. A `1 GiB` heap of millions of small structs containing pointers can take orders of magnitude longer to mark.
6. **No per-request timing control:** Unlike C++ destructors or Rust's deterministic `Drop`, Go provides no mechanism to say "defer GC during this critical 2 ms trading window." `runtime.GC()` and `debug.SetGCPercent` are process-wide blunt instruments.

## Measuring GC Overhead Before You Optimize

Never guess whether GC is your bottleneck. Go ships four built-in tools that expose exact numbers with minimal effort.

### 1. Real-Time Cycle Logs with `GODEBUG=gctrace=1`

Setting `GODEBUG=gctrace=1` prints one diagnostic line to `stderr` for every completed GC cycle—no code changes or rebuilds required:

```bash
GODEBUG=gctrace=1 ./myservice
```

```text
gc 3 @0.215s 2%: 0.021+1.2+0.010 ms clock, 0.084+0.35/1.1/2.3+0.040 ms cpu, 4->5->2 MB, 5 MB goal, 0 MB stacks, 0 MB globals, 8 P
│  │  │      │   │     │   │               │     │    │   │   │             │  │  │     │          │            │             └─ GOMAXPROCS (8 logical Ps)
│  │  │      │   │     │   │               │     │    │   │   │             │  │  │     │          │            └─ global roots scanned
│  │  │      │   │     │   │               │     │    │   │   │             │  │  │     │          └─ goroutine stack size scanned
│  │  │      │   │     │   │               │     │    │   │   │             │  │  │     └─ heap target that triggered this cycle
│  │  │      │   │     │   │               │     │    │   │   │             │  │  └─ live heap after sweep (2 MB)
│  │  │      │   │     │   │               │     │    │   │   │             │  └─ heap at end of mark (5 MB)
│  │  │      │   │     │   │               │     │    │   │   │             └─ heap at GC start (4 MB)
│  │  │      │   │     │   │               │     │    │   │   └─ STW mark termination CPU
│  │  │      │   │     │   │               │     │    │   └─ idle mark worker CPU (2.3 ms)
│  │  │      │   │     │   │               │     │    └─ dedicated background mark CPU (1.1 ms)
│  │  │      │   │     │   │               │     └─ mark assist CPU paid by mutators (0.35 ms)
│  │  │      │   │     │   │               └─ STW sweep termination CPU
│  │  │      │   │     │   └─ STW mark termination wall-clock (0.010 ms)
│  │  │      │   │     └─ concurrent mark wall-clock (1.2 ms)
│  │  │      │   └─ STW sweep termination wall-clock (0.021 ms)
│  │  │      └─ cumulative % of CPU spent in GC since startup
│  │  └─ seconds since program start
│  └─ GC cycle number
```

> [!TIP]
> Watch the **first number** in the middle CPU triplet (`0.35/1.1/2.3`). That first value is **mark assist CPU**. If it grows large relative to background marking, your application goroutines are stalling on allocations.

### 2. Benchmark Profiling (`-benchmem` and `-memprofile`)

When optimizing a parser, serializer, or hot handler, capture allocation profiles directly from Go's test runner:

```bash
go test -bench=BenchmarkEncode -benchmem -memprofile=mem.out ./...
go tool pprof -http=:8080 mem.out
```

Inside `pprof`, distinguish between two critical views:

- **`alloc_objects` / `alloc_space`:** cumulative allocations made at a call site since process start, regardless of whether they were later freed. This reveals **GC churn** (short-lived garbage driving frequent cycles).
- **`inuse_objects` / `inuse_space`:** objects still reachable right now. This reveals **live heap footprint** and memory leaks.

### 3. On-Demand Heap Snapshots with `runtime/pprof`

For running binaries, capture a heap profile directly with `runtime/pprof` (or expose `/debug/pprof/heap` over HTTP via `net/http/pprof`):

```go
package main

import (
	"log"
	"os"
	"runtime/pprof"
)

func writeHeapSnapshot(path string) error {
	f, err := os.Create(path)
	if err != nil {
		return err
	}
	defer f.Close()
	return pprof.WriteHeapProfile(f)
}

func main() {
	// ... run workload ...
	if err := writeHeapSnapshot("heap_prod.pprof"); err != nil {
		log.Fatal(err)
	}
}
```

### 4. Escape Analysis with `-gcflags="-m"`

Ask the compiler which values stay on the stack and which escape to the heap:

```go
package main

import "fmt"

type point struct{ x, y int }

func makeOnStack() point {
	p := point{x: 1, y: 2}
	return p // returned by value: stays on stack
}

func makeOnHeap() *point {
	p := point{x: 1, y: 2}
	return &p // address outlives function frame: escapes to heap
}

func main() {
	a := makeOnStack()
	b := makeOnHeap()
	fmt.Println(a, b)
}
```

Run `go build -gcflags="-m" .` and watch two things happen:

1. **Inlining runs before escape analysis** (`can inline makeOnStack`, `inlining call to makeOnHeap`). Flattening a tiny function into its caller removes the function boundary and often eliminates escapes altogether.
2. **Interface arguments (`fmt.Println`) cause escapes** because values boxed into `any` (`...any`) typically escape to the heap.

## Five Code Patterns That Cut GC Pressure

Once profiling pinpoints a hot allocation site, five idiomatic patterns eliminate the majority of GC overhead.

### 1. Pre-Allocate Slices and Maps

Appending to a zero-capacity slice repeatedly allocates larger backing arrays and copies old elements over, leaving every discarded array for the collector.

```go
// High churn: repeated reallocations and copies as capacity grows
func buildIDsSlow(n int) []int {
	var ids []int
	for i := 0; i < n; i++ {
		ids = append(ids, i)
	}
	return ids
}

// Single allocation: backing array sized upfront
func buildIDsFast(n int) []int {
	ids := make([]int, 0, n)
	for i := 0; i < n; i++ {
		ids = append(ids, i)
	}
	return ids
}
```

The same rule applies to maps when you know the approximate cardinality: `make(map[string]Item, expectedLen)`.

### 2. Reuse Short-Lived Buffers with `sync.Pool`

If an HTTP endpoint handles 100,000 requests per second and allocates a fresh `bytes.Buffer` per request, that generates 100,000 heap objects every second for GC to sweep. `sync.Pool` caches temporary objects across goroutines (and automatically drains unused items across GC cycles so memory does not leak).

```go
var bufPool = sync.Pool{
	New: func() any {
		return new(bytes.Buffer)
	},
}

func writeResponse(w io.Writer, payload []byte) error {
	buf := bufPool.Get().(*bytes.Buffer)
	buf.Reset()
	defer func() {
		// Avoid pinning huge buffers in the pool after an outlier request.
		if buf.Cap() <= 64*1024 {
			bufPool.Put(buf)
		}
	}()

	buf.Write(payload)
	_, err := w.Write(buf.Bytes())
	return err
}
```

> [!TIP]
> Always call `Reset()` before using a pooled buffer, and guard `Put()` with a capacity cap so one giant outlier payload does not permanently inflate your pool's memory footprint.

### 3. Eliminate Pointers in Large Maps

During marking, the GC must trace every bucket of a map if *either* the key or value type contains pointers (including `string`, slices, maps, or interfaces). A `map[string]*User` with 5 million entries forces the collector to scan 5 million entries on every single cycle—even if the map is read-only.

When both key and value types are **pointer-free**, the runtime marks the type descriptor as `noscan` and **skips the entire map bucket array during marking**:

```go
// Expensive for GC: string keys and *User values force full bucket scanning
cacheSlow := make(map[string]*User)

// GC-invisible: neither key nor value contains pointers; buckets are skipped
type CompactUser struct {
	ID    uint64
	Name  [32]byte // fixed-width array instead of string header + pointer
	Score float64
}

cacheFast := make(map[uint64]CompactUser)
```

### 4. Build Strings with `strings.Builder`

Go strings are immutable. Concatenating with `+=` inside a loop allocates a brand-new string and copies all accumulated bytes on every iteration—turning a linear loop into $O(n^2)$ allocation work.

```go
// Slow: O(n^2) allocations and copying
func encodeCSVSlow(rows [][]string) string {
	var out string
	for _, row := range rows {
		for _, field := range row {
			out += field + ","
		}
		out += "\n"
	}
	return out
}

// Fast: accumulates into one internal []byte and converts without a final copy
func encodeCSVFast(rows [][]string, estimatedBytes int) string {
	var b strings.Builder
	b.Grow(estimatedBytes)
	for _, row := range rows {
		for _, field := range row {
			b.WriteString(field)
			b.WriteByte(',')
		}
		b.WriteByte('\n')
	}
	return b.String()
}
```

### 5. Zero-Copy `string` ↔ `[]byte` Conversions (`unsafe`)

Standard `string(b)` and `[]byte(s)` conversions allocate and copy to preserve string immutability. On audited, ultra-hot serialization paths (Go 1.20+), you can avoid the copy using `unsafe.String` and `unsafe.Slice`:

```go
import "unsafe"

// bytesToString creates a string header pointing at b's backing array.
// Caller must guarantee b is never mutated afterward.
func bytesToString(b []byte) string {
	return unsafe.String(unsafe.SliceData(b), len(b))
}

// stringToBytes returns a read-only byte slice view of s.
// Caller must NEVER write to the returned slice.
func stringToBytes(s string) []byte {
	return unsafe.Slice(unsafe.StringData(s), len(s))
}
```

> [!CAUTION]
> Mutating a slice returned by `stringToBytes` violates Go's memory model. It can cause silent data races, corrupt shared strings, or trigger a segmentation fault (`SIGSEGV`) if the string literal lives in read-only memory. Reach for `unsafe` only after profiling proves copying is a genuine bottleneck—never as a default replacement for `strings.Builder`.

## Practical Workflow and Cheatsheet

Every GC optimization trades simplicity or safety margin for throughput. Apply them in strict order:

1. **Write clear, idiomatic Go first.** Plain slices, maps, and `strings.Builder` are already fast enough for 95% of code.
2. **Measure second.** Run `GODEBUG=gctrace=1` and `go tool pprof` (`alloc_objects` and `inuse_objects`) to confirm GC is actually a bottleneck.
3. **Optimize only verified hot paths.** Flattening a 5-million-entry request-path cache pays off enormously; flattening a 20-entry startup config map only hurts readability.

| Strategy | When to Use It | Concrete Technique |
|----------|----------------|--------------------|
| Pre-allocate collections | Approximate element count is known | `make([]T, 0, n)` or `make(map[K]V, n)` |
| Pool temporary objects | High-frequency buffer/struct churn on hot paths | `sync.Pool` with `Reset()` and max-cap check before `Put()` |
| Strip pointers from large maps | Multi-million-entry maps drive long mark cycles | Use pointer-free keys/values (`uint64`, flat structs, `[N]byte`) |
| Avoid loop `+=` on strings | Building dynamic text or CSV/JSON output | `strings.Builder` with `Grow()` |
| Tune runtime knobs | Container OOMs or CPU/RAM balance needs adjustment | Set `GOMEMLIMIT` below cgroup cap; adjust `GOGC` only with metrics |

## Related Chapters & Further Reading

- [208. GC Internals and Pacer](208-gc-internals-pacer.md)
- [255. Write Barriers and Mark Assist](255-write-barrier-mark-assist.md)
- [219. `sync.Pool` and Zero-Alloc Patterns](219-sync-pool-zero-alloc.md)
- [235. String and `[]byte` Internals](235-string-byte-internals.md)
- [222. `pprof` and Execution Tracer Under the Hood](222-pprof-trace-under-the-hood.md)
- [25c. Escape Analysis and Struct Alignment](../03-memory/25c-escape-analysis-alignment.md)
- [182. Memory Allocations & GC](../24-performance-engineering/182-memory-allocations-gc.md)
- Source inspiration: [Inside Go's Garbage Collector](https://kaizakin.site/blogs/inside-go-garbage-collector) by Karthik Balasubramanian
