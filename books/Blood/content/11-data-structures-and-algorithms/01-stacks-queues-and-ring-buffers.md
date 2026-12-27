# Stacks, Queues & Zero-Alloc Ring Buffers

In systems programming, unbounded queues hide latency spikes and OOM failures. Blood's value semantics, explicit `mut` parameters, and `@budget` annotations make fixed-capacity stacks and ring buffers straightforward to write—and impossible to accidentally turn into allocating code during a refactor.

## Fixed-Capacity Ring Buffer

A ring buffer stores elements in a pre-allocated `Vec<Option<T>>` with `head`, `tail`, and `len` indices. Once constructed, every `push`, `pop`, and `peek_view` runs in $O(1)$ time with zero heap allocations.

```blood
pub enum RingError {
    Full,
    Empty,
}

pub struct RingBuf<T> {
    slots: Vec<Option<T>>,
    head: u64,
    tail: u64,
    len: u64,
    cap: u64,
}

pub fn new_ring<T>(capacity: u64) -> RingBuf<T> {
    let slots = Vec.with_capacity(capacity);
    let i: u64 = 0;
    while i < capacity {
        slots.push(Option.None);
        i += 1;
    }
    RingBuf { slots, head: 0, tail: 0, len: 0, cap: capacity }
}

@budget(max_heap_allocs: 0, max_buffer_copies: 0)
pub fn ring_push<T>(mut rb: RingBuf<T>, move item: T) fails { RingError } {
    if rb.len == rb.cap {
        fail RingError.Full;
    }
    rb.slots.set(rb.tail, Option.Some(move item));
    rb.tail = (rb.tail + 1) % rb.cap;
    rb.len += 1;
}

@budget(max_heap_allocs: 0, max_buffer_copies: 0)
pub fn ring_pop<T>(mut rb: RingBuf<T>) -> T fails { RingError } {
    if rb.len == 0 {
        fail RingError.Empty;
    }
    let slot = rb.slots.replace(rb.head, Option.None);
    rb.head = (rb.head + 1) % rb.cap;
    rb.len -= 1;
    match slot {
        Option.Some(v) => v,
        Option.None => fail RingError.Empty,
    }
}
```

### Zero-Copy Peeking with `view`

When inspecting the front of the queue without removing it, borrow via `get_view` instead of cloning with `get`:

```blood
@budget(max_heap_allocs: 0, max_buffer_copies: 0)
pub fn ring_peek<T>(rb: view RingBuf<T>) -> Option<view T> {
    if rb.len == 0 {
        return Option.None;
    }
    match rb.slots.get_view(rb.head) {
        Option.Some(Option.Some(v)) => Option.Some(v),
        _ => Option.None,
    }
}
```

## Property-Testing FIFO Semantics Against a Reference Model

Instead of writing three hand-picked unit tests, compare `RingBuf<u64>` against a naive `Vec<u64>` model across random push/pop sequences using `std.Tape`:

```blood
@test
fn ring_matches_fifo_model(seed: u64, mut random: std.Tape) {
    let cap: u64 = random.u64_range(1, 16);
    let rb = new_ring<u64>(cap);
    let model = Vec.new<u64>();

    let step: u64 = 0;
    while step < 120 {
        if random.bool() {
            let val = random.u64_range(0, 1000);
            let res = try ring_push(mut rb, move val);
            if model.len() == cap {
                std.assert(res.is_err());
            } else {
                std.assert(res.is_ok());
                model.push(val);
            }
        } else {
            let res = try ring_pop(mut rb);
            if model.is_empty() {
                std.assert(res.is_err());
            } else {
                let expected = model.remove(0);
                std.assert_eq(res ?? 0, expected);
            }
        }
        std.assert_eq(rb.len, model.len());
        step += 1;
    }
}
```

## When to Prefer a Ring Buffer Over `Vec`

- **Bounded streaming logs and telemetry**: Drop oldest or apply backpressure when `RingError.Full` triggers.
- **Work-stealing and producer/consumer queues**: Wrap `RingBuf<T>` inside `std.sync.Mutex.with` for deterministic, bounded memory usage under bursty load.
- **Power-of-two optimization**: When `cap` is guaranteed to be a power of two (expressible with a refinement type), `(idx + 1) & (cap - 1)` replaces integer modulo division on hot paths.
