---
title: Advanced Lifetime Patterns
---

# Advanced Lifetime Patterns

Once you master basic `'a` annotations and elision, four advanced lifetime patterns appear repeatedly in real-world Rust libraries: **Higher-Ranked Trait Bounds (`for<'a>`)**, **Rust 2024 RPIT `use<...>` precise capturing**, **what `'static` actually means**, and **replacing self-referential lifetimes with indices or `Arc`**.

## 1. Higher-Ranked Trait Bounds (HRTBs): `for<'a>`

Suppose a function accepts a callback that must work on a **temporary reference created inside the function itself**—not a reference chosen by the caller:

```rust
// WRONG: `fn call_with_local<'a, F: Fn(&'a str)>(f: F)`
// Because `'a` is chosen by the CALLER, it outlives the local `String` inside the function!

// RIGHT: `for<'a>` means `F` must work for ANY lifetime `'a` chosen by the callee.
fn with_temp_line<F>(f: F) -> usize
where
    F: for<'a> Fn(&'a str) -> usize,
{
    let local = String::from("ephemeral line");
    f(&local)
}

fn main() {
    let len = with_temp_line(|s| s.len());
    assert_eq!(len, 14);
}
```

In fact, when you write `F: Fn(&str) -> usize`, Rust's elision rules automatically desugar it to `F: for<'a> Fn(&'a str) -> usize`. You need explicit `for<'a>` whenever you bind a custom trait like `for<'de> serde::Deserialize<'de>` or `for<'a> Fn(&'a [u8]) -> &'a [u8]`.

## 2. Rust 2024 Edition: RPIT Lifetime Capture and `use<...>`

In **Rust 2024 edition** (Rust 1.85+), return-position `impl Trait` (`-> impl Iterator<Item = ...>`) **captures all in-scope lifetime and generic parameters by default**.

This fixes a longstanding Rust 2021 ergonomics trap, and pairs with the **`use<...>` precise capturing syntax** when you want to declare that the returned opaque type does *not* borrow from one of the parameters:

```rust
// Rust 2024: By default, `-> impl Iterator<Item = u32>` captures BOTH `data` and `_tag`.
// With `+ use<'a>`, we tell callers the returned iterator ONLY borrows `data`,
// so `_tag` can be dropped immediately while the iterator is still alive!
fn doubled_values<'a>(data: &'a [u32], _tag: &str) -> impl Iterator<Item = u32> + use<'a> {
    data.iter().map(|&x| x * 2)
}

fn main() {
    let nums = vec![1, 2, 3];
    let iter = {
        let temp_tag = String::from("metrics");
        doubled_values(&nums, &temp_tag)
        // `temp_tag` is dropped here, and `iter` remains completely valid!
    };
    let out: Vec<u32> = iter.collect();
    assert_eq!(out, vec![2, 4, 6]);
}
```

## 3. The `'static` Misconception

`T: 'static` does **not** mean "the value lives forever in read-only memory." It means:

> **`T` contains no non-`'static` borrowed references**—so the owner is free to keep `T` alive for as long as it wants, including moving it to a background `std::thread::spawn` or `tokio::spawn` task.

- `String`, `Vec<u8>`, `i32`, and `Arc<Config>` are all `'static`—even though they are heap-allocated at runtime and dropped seconds later!
- `&'a str` (where `'a` is a local borrow) is **not** `'static`.

## 4. Avoiding Lifetime Soup in Structs

If a struct starts accumulating three or four lifetime parameters (`struct Engine<'a, 'b, 'c>`), pause and ask whether references are the right ownership model:

| Situation | Better Pattern Than `&'a T` in Structs |
|-----------|----------------------------------------|
| Long-lived shared config or read-only data | `Arc<Config>` (cheap atomic refcount clone, `'static`) |
| Graph / AST / arena nodes pointing at each other | Integer indices (`usize` / `NodeId(u32)`) into a `Vec<Node>` |
| Slice of a larger owned buffer (e.g., parsed HTTP headers) | `bytes::Bytes` (zero-copy refcounted slice) or `(usize, usize)` byte spans |
| Borrowed-or-owned strings in parsers | `Cow<'a, str>` |
