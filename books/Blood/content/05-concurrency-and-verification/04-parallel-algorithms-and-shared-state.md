# Shared-State Hazards & Parallel Algorithms

Concurrency and parallelism solve different problems. **Concurrency** structures a program that juggles multiple independent activities (such as handling two incoming client requests while waiting on disk). **Parallelism** uses multiple CPU cores simultaneously to finish one large computation faster. Both break down quickly when multiple tasks mutate shared state without clear ownership boundaries.

## The Check-Then-Act Race

Suppose two ticket clerks run concurrently against the same inventory counter, and one seat remains (`available == 1`):

1. Clerk A reads `available` and sees `1`.
2. Clerk B reads `available` and also sees `1`.
3. Clerk A issues a ticket and writes `available = 0`.
4. Clerk B issues a ticket and writes `available = 0`.

Neither clerk mistyped a number, and every individual read and write was valid on its own. Yet two customers walk away with the same seat because **reading the invariant and updating the state were not atomic**.

## How Blood Eliminates Unsynchronized Shared Mutation

Blood addresses shared-state hazards at three layers:

1. **Ownership & non-aliasing mutation:** Two tasks cannot hold simultaneous mutable access to the same value. Sharing mutable state across concurrent tasks requires an explicit synchronization boundary (a channel, actor/owner task, or atomic/locked cell).
2. **Structured lifetimes (`scope` / `fork`):** Child tasks cannot outlive the lexical `scope` that created them, eliminating dangling references to stack-owned data.
3. **Deterministic schedule testing (`Tasks.Deterministic`):** Because concurrency bugs depend on interleaving order, running the same `scope` under `Tasks.Deterministic` lets you reproduce and shrink failing schedules instead of hoping a rare race triggers in CI.

## Reasoning About Parallelism: Work and Span

Before parallelizing an algorithm, measure two quantities:

- **Work ($W$):** The total number of operations performed across all tasks (equivalent to running on 1 core).
- **Span / Depth ($D$):** The length of the longest sequential dependency chain (the fastest possible time with infinitely many cores).

By Brent's Law, the speedup on $P$ cores is bounded by both $P$ and the available parallelism $W / D$. If a loop has a serial bottleneck (like appending every result into one shared lock-protected list), the span grows linearly with $N$ and adding cores yields little gain.

## Data-Parallel Patterns in Blood

### 1. Partitioned Map-Reduce (Divide and Conquer)

Splitting an immutable slice into disjoint halves lets child tasks compute partial aggregates in parallel with zero lock contention, then combine the two scalar results at the parent:

```blood
fn sum_slice(xs: view [u64]) -> u64 {
    let mut total: u64 = 0
    for x in xs {
        total += x
    }
    total
}

fn parallel_sum(xs: view [u64]) -> u64 needs { std.sync.Tasks } {
    if xs.len() <= 4096 {
        return sum_slice(xs)
    }
    let mid = xs.len() / 2
    let left = xs[0..mid]
    let right = xs[mid..xs.len()]

    let (a, b) = std.sync.scope(|s| {
        let t1 = s.fork(|| parallel_sum(left))
        let t2 = s.fork(|| parallel_sum(right))
        (t1.join(), t2.join())
    })
    a + b
}
```

Key properties of this pattern:

- **Granularity threshold (`<= 4096`):** Below a cut-off size, fork/join overhead outweighs parallel gains, so recursion falls back to a tight sequential loop.
- **Zero shared writes:** Both children only read disjoint `view [u64]` sub-slices and return owned `u64` totals.
- **Associative combine:** Addition is associative, so splitting at any midpoint produces the exact same answer (watch out for floating-point `f64`, where re-association can change rounding!).

### 2. Coordination Without Shared Mutable Memory

When concurrent workers *must* coordinate—such as a booking coordinator or rate limiter—prefer **single-owner state** over scattered locks:

- Route state transitions (`Reserve`, `Cancel`, `Query`) through one owner or transactional boundary that serializes decisions.
- Keep messages small and immutable (owned values passed by `move`).
- Verify the serialized state machine first with `pkg/verify` (exhaustive BFS) before wiring it to concurrent callers.
