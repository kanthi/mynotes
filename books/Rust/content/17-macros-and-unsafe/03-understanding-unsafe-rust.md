---
title: Understanding Unsafe Rust
---

# Understanding Unsafe Rust

`unsafe` in Rust does **not** disable the borrow checker or turn off safety checks globally. Instead, it grants access to exactly **five superpowers** where the compiler cannot statically prove memory safety, shifting the proof obligation onto you.

## The Five Unsafe Superpowers

Inside an `unsafe { ... }` block (or `unsafe fn`), you may:

1. **Dereference a raw pointer** (`*const T` or `*mut T`).
2. **Call an `unsafe` function or method** (including all C FFI functions).
3. **Access or modify a mutable static variable** (`static mut` — strongly discouraged; prefer atomics or `Mutex`/`OnceLock`).
4. **Implement an `unsafe` trait** (such as `Send`, `Sync`, or `GlobalAlloc`).
5. **Access fields of a `union`** (other than writing to `Copy` / `ManuallyDrop` fields).

Everything else—lifetime checking, move semantics, type checking, slice bounds checks—remains **100% active** inside `unsafe`.

## Rust 2024 Edition Safety Tightening

**Rust 2024 edition** (Rust 1.85+) significantly narrows accidental `unsafe` surfaces:

- **`unsafe_op_in_unsafe_fn` warns by default:** Writing `unsafe fn foo()` documents that *callers* must uphold preconditions; it no longer silently allows unsafe operations inside the body without explicit inner `unsafe { ... }` blocks.
- **`unsafe extern "C" { ... }` is mandatory:** External FFI blocks must be marked `unsafe extern`, and individual known-safe FFI functions can be opted in with `safe fn`.
- **Unsafe attributes require `#[unsafe(...)]`:** Attributes that can cause UB if misused—such as `#[unsafe(no_mangle)]`, `#[unsafe(export_name = "...")]`, and `#[unsafe(link_section = "...")]`—must be explicitly wrapped in `unsafe(...)`.
- **References to `static mut` are disallowed:** Creating `&STATIC_MUT` or `&mut STATIC_MUT` is a hard deny lint; use `&raw const` / `&raw mut` (stabilized in Rust 1.82) or replace `static mut` with `Atomic*`, `OnceLock`, or `LazyLock`.
- **`std::env::set_var` and `remove_var` are `unsafe`:** Mutating process environment variables concurrently with C libraries reading `getenv` is a data race on POSIX.

## What Undefined Behavior (UB) Actually Means

In Rust, violating safety invariants does not merely "return garbage"—it triggers **Undefined Behavior**, which allows LLVM's optimizer to assume the code path is unreachable and miscompile unrelated code anywhere in the binary.

Common sources of UB in unsafe Rust:

- **Aliasing violations:** Holding a live `&mut T` while another pointer reads or writes the same memory (modeled by **Stacked Borrows** and **Tree Borrows**).
- **Dangling or unaligned dereferences:** Reading through a misaligned `*const u64` (use `ptr::read_unaligned` instead).
- **Invalid values:** Creating a `bool` whose byte is `2`, a `char` outside Unicode scalar values, a `&T` that is null, or reading uninitialized memory (`MaybeUninit<T>`).
- **Unwinding across an `extern "C"` boundary** without `extern "C-unwind"`.

## Encapsulating `unsafe` Behind a Sound Safe API

The hallmark of idiomatic unsafe Rust is a **small, audited `unsafe` core** wrapped in a **100% safe abstraction** whose invariants cannot be violated by any safe caller.

```rust
/// Splits a mutable slice into two non-overlapping mutable slices at `mid`.
pub fn split_at_mut_manual<T>(slice: &mut [T], mid: usize) -> (&mut [T], &mut [T]) {
    let len = slice.len();
    assert!(mid <= len, "mid ({mid}) out of bounds for slice of len {len}");

    let ptr = slice.as_mut_ptr();
    // SAFETY:
    // 1. `mid <= len` was verified above, so both ranges lie within `slice`.
    // 2. The two returned slices `[0..mid)` and `[mid..len)` are strictly disjoint,
    //    preserving Rust's aliasing rule for `&mut [T]`.
    // 3. `ptr` is valid, properly aligned, and initialized for `len` elements of `T`.
    unsafe {
        (
            std::slice::from_raw_parts_mut(ptr, mid),
            std::slice::from_raw_parts_mut(ptr.add(mid), len - mid),
        )
    }
}

fn main() {
    let mut data = [1, 2, 3, 4, 5];
    let (left, right) = split_at_mut_manual(&mut data, 2);
    left[0] = 10;
    right[0] = 30;
    assert_eq!(data, [10, 2, 30, 4, 5]);
}
```

## Verifying Unsafe Code with Miri

**Miri** is Rust's official Undefined Behavior interpreter. It executes your test suite while checking every pointer provenance tag, alignment, uninitialized byte, data race, and memory leak:

```bash
rustup +nightly component add miri
cargo +nightly miri test
```

> [!TIP]
> **Rust 1.99+ Allocator Hygiene:** Avoid "unleaking" pointers returned by `Box::leak` via `Box::from_raw` later. Modern Rust recommends `Box::into_non_null` / `Box::into_raw` when you intend to reclaim ownership, because `Box::leak` grants a `'static` reference that can interact poorly with compiler aliasing optimizations.
