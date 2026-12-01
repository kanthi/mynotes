---
title: Shared and Mutable References
---

# Shared and Mutable References

Moving ownership into every helper function would be exhausting. **Borrowing** lets you grant temporary access to a value via references without transferring ownership—while enforcing Rust's core aliasing law at compile time:

> **Aliasing XOR Mutability:** At any point in time, you may have **either** any number of shared references (`&T`) **or** exactly one exclusive mutable reference (`&mut T`)—never both simultaneously.

## Why "Shared vs. Exclusive" Is Better Than "Immutable vs. Mutable"

Calling `&T` "immutable" and `&mut T` "mutable" is a helpful beginner approximation, but the deeper truth is **aliasing**:

- **`&T` is a shared reference:** Multiple readers may alias the same memory concurrently. Mutation is disallowed *unless* mediated through an interior-mutability primitive (`Cell`, `RefCell`, `Mutex`, `Atomic*`).
- **`&mut T` is an exclusive reference:** Guaranteed to have **no other live aliases** anywhere in the program. This single invariant prevents iterator invalidation, prevents data races, and gives LLVM C's `restrict` (`noalias`) optimization guarantees automatically!

## Non-Lexical Lifetimes (NLL)

A borrow does **not** last until the closing `}` of its block—it ends immediately after its **last use**:

```rust
fn main() {
    let mut scores = vec![10, 20, 30];

    let first = &scores[0];
    println!("First score: {first}");
    // `first` is never used again, so the shared borrow ends RIGHT HERE (NLL).

    scores.push(40); // Exclusive `&mut scores` is completely valid!
    assert_eq!(scores, [10, 20, 30, 40]);
}
```

## Split Borrows Across Disjoint Struct Fields

The borrow checker understands that distinct fields of a struct do not overlap in memory, so you can hold simultaneous `&mut` references to different fields:

```rust
struct Metrics {
    requests: u64,
    errors: u64,
}

fn main() {
    let mut m = Metrics { requests: 100, errors: 2 };
    let req = &mut m.requests;
    let err = &mut m.errors;
    *req += 1;
    *err += 1;
    assert_eq!((m.requests, m.errors), (101, 3));
}
```

For slices, the compiler cannot statically prove two runtime indices `v[i]` and `v[j]` are distinct, so use `slice.split_at_mut(mid)` or `slice.get_disjoint_mut([i, j])` (stabilized in Rust 1.86) to obtain multiple disjoint `&mut` references safely!

## Reborrowing: Why `&mut T` Can Be Passed Multiple Times

`&mut T` is **not `Copy`** (copying an exclusive reference would violate uniqueness). Yet this compiles cleanly:

```rust
fn add_one(x: &mut i32) {
    *x += 1;
}

fn main() {
    let mut val = 10;
    let r: &mut i32 = &mut val;
    add_one(r); // Implicitly REBORROWS as `&mut *r` for the duration of the call
    add_one(r); // `r` is still valid once the first call returns!
    assert_eq!(*r, 12);
}
```

When a function expects a concrete `&mut T`, `rustc` automatically inserts an implicit **reborrow** (`&mut *r`), temporarily freezing `r` until the callee returns. Note that implicit reborrowing does **not** happen when passing `r` into a generic `fn foo<U>(u: U)`—in that case, `r` is moved unless you explicitly write `&mut *r`.
