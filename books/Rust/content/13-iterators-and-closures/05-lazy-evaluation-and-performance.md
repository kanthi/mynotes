---
title: Lazy Evaluation and Performance
---

# Lazy Evaluation and Performance

Iterators in Rust are **lazy**: constructing a chain of adaptors like `.iter().filter(...).map(...).take(...)` allocates nothing and executes zero iterations. Work happens only when a **consumer** (such as `.collect()`, `.sum()`, `.fold()`, or a `for` loop) pulls items through the pipeline. Because every adaptor is a distinct generic struct, `rustc` and LLVM monomorphize the entire chain into a single tight loop—often matching or beating hand-written C.

## Why Lazy Pipelines Avoid Intermediate Allocations

In eager languages or naive collection code, each transformation allocates a temporary `Vec<T>`, iterates over memory, writes results, and passes them to the next stage. That destroys CPU cache locality and multiplies allocator traffic.

With Rust iterators, each element flows vertically through all stages in CPU registers before the next element is fetched:

```rust
fn sum_even_squares_iter(nums: &[i64]) -> i64 {
    nums.iter()
        .copied()
        .filter(|&n| n % 2 == 0)
        .map(|n| n * n)
        .sum()
}

fn main() {
    let data: Vec<i64> = (1..=1_000_000).collect();
    assert_eq!(sum_even_squares_iter(&data), 166_666_916_666_500_000);
}
```

### What LLVM Generates

Because `Filter` and `Map` wrap the inner iterator by value (not behind a `dyn Iterator` vtable), LLVM inlines `next()` across every layer. The compiled assembly contains:

- **Zero heap allocations** (no temporary vectors).
- **Zero dynamic dispatch** (all closures are statically inlined).
- **Zero bounds checks** on slice iteration, because `slice::Iter` tracks raw start/end pointers internally rather than indexing `slice[i]`.

## Internal Iteration: Why `fold` and `try_fold` Beat `next()`

Most programmers picture iterators as purely external (`while let Some(x) = iter.next()`). For complex adaptors like `Chain`, `FlatMap`, or `Filter`, external iteration must re-check a state tag (e.g., "am I in the first iterator or the second?") on **every single element**.

Internal iteration via `Iterator::fold` and `Iterator::try_fold` inverts control: the adaptor runs its own specialized tight loops back-to-back and invokes your accumulator closure directly.

```rust
fn sum_two_slices(a: &[u64], b: &[u64]) -> u64 {
    // Chain::fold runs one tight loop over `a`, then one tight loop over `b`,
    // eliminating the per-element branch that a manual `next()` loop pays.
    a.iter().chain(b.iter()).copied().sum()
}

fn checked_sum(a: &[u64], b: &[u64]) -> Option<u64> {
    // try_fold short-circuits immediately on overflow while keeping internal iteration
    a.iter()
        .chain(b.iter())
        .try_fold(0u64, |acc, &x| acc.checked_add(x))
}

fn main() {
    let left = [10, 20, 30];
    let right = [40, 50];
    assert_eq!(sum_two_slices(&left, &right), 150);
    assert_eq!(checked_sum(&left, &right), Some(150));
    assert_eq!(checked_sum(&[u64::MAX], &[1]), None);
}
```

### Key Takeaway for Custom Iterators

If you implement a custom iterator that combines multiple underlying sources (like a segmented buffer or ring buffer), overriding `fold` and `try_fold` can deliver 2x–5x speedups on consumers like `.sum()`, `.for_each()`, `.find()`, and `.all()`.

## `size_hint`, `ExactSizeIterator`, and Single-Allocation `collect()`

When you call `.collect::<Vec<_>>()`, `Vec` asks the iterator for `size_hint() -> (usize, Option<usize>)` to pre-allocate capacity once instead of growing repeatedly (`0 -> 4 -> 8 -> 16 -> ...`).

| Iterator chain | `size_hint()` lower bound | `collect::<Vec<_>>()` behavior |
|----------------|---------------------------|--------------------------------|
| `(0..10_000).map(\|x\| x * 2)` | `10_000` (exact) | Allocates once for 10,000 elements, writes without reallocation checks |
| `(0..10_000).filter(\|x\| x % 2 == 0)` | `0` (upper bound `10_000`) | Cannot trust exact length; starts small and grows dynamically |
| `v.into_iter().map(...)` (same size/align) | Exact + `TrustedLen` | Rust's standard library can **reuse the existing `Vec` allocation in-place** |

### In-Place Allocation Reuse

In the standard library, `vec.into_iter().map(f).collect::<Vec<U>>()` uses specialization (`InPlaceIterable`) so that when `size_of::<T>() == size_of::<U>()` and `align_of::<T>() == align_of::<U>()`, `collect()` writes the mapped elements directly back into the original heap buffer with **zero new allocation**.

```rust
fn transform_in_place(nums: Vec<u32>) -> Vec<i32> {
    let old_ptr = nums.as_ptr() as usize;
    let out: Vec<i32> = nums.into_iter().map(|n| n as i32).collect();
    // On standard allocators with matching layout, out reuses nums's buffer!
    let _reused = (out.as_ptr() as usize) == old_ptr;
    out
}

fn main() {
    let res = transform_in_place(vec![1, 2, 3, 4]);
    assert_eq!(res, vec![1, 2, 3, 4]);
}
```

## Auto-Vectorization (SIMD) and Bounds-Check Elimination

Indexing in a `for i in 0..data.len()` loop often prevents LLVM from auto-vectorizing because a panic on an out-of-bounds index is an observable side effect. Slice iterators (`chunks_exact`, `zip`, `iter`) prove bounds statically to LLVM, unlocking AVX2/NEON SIMD instructions automatically.

```rust
pub fn dot_product_simd_friendly(a: &[f32], b: &[f32]) -> f32 {
    // zip() truncates to the shorter slice and eliminates per-element bounds checks.
    a.iter().zip(b.iter()).map(|(&x, &y)| x * y).sum()
}

pub fn sum_chunks_unrolled(data: &[u32]) -> u32 {
    let chunks = data.chunks_exact(8);
    let rem = chunks.remainder();
    let mut acc = [0u32; 8];
    for chunk in chunks {
        for (a, &v) in acc.iter_mut().zip(chunk) {
            *a = a.wrapping_add(v);
        }
    }
    acc.into_iter().fold(0u32, u32::wrapping_add)
        .wrapping_add(rem.iter().copied().fold(0u32, u32::wrapping_add))
}

fn main() {
    assert_eq!(dot_product_simd_friendly(&[1.0, 2.0, 3.0], &[4.0, 5.0, 6.0]), 32.0);
    let buf = vec![1u32; 100];
    assert_eq!(sum_chunks_unrolled(&buf), 100);
}
```

## When Iterators Are Not Faster (and How to Spot It)

- **Deeply nested `flat_map` or `Box<dyn Iterator>`:** Dynamic dispatch (`Box<dyn Iterator>`) blocks inlining and vectorization. Keep hot loops statically typed.
- **Forgotten consumers:** Writing `v.iter().map(|x| do_work(x));` does nothing—Rust emits the `#[must_use]` warning `iterators are lazy and do nothing unless consumed`. Use `for x in &v` or `.for_each(...)` for side effects.
- **Unpredictable `filter` + `collect`:** If you know roughly how many items pass a filter, pre-allocate with `Vec::with_capacity(est)` and use `out.extend(iter)` instead of `.collect()`.
- **Always measure in `--release`:** Debug builds (`cargo run`) do not inline iterator adaptors and can be 10x–30x slower than release builds (`cargo run --release`). Benchmark with `criterion` before rewriting clean iterator code into manual loops.
