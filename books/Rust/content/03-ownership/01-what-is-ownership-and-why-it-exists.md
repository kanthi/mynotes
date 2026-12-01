---
title: What is Ownership and Why Does It Exist?
---

# What is Ownership and Why Does It Exist?

Every systems language must answer one fundamental question: **who is responsible for freeing memory (and other OS resources like file descriptors, sockets, and locks), and when?**

- **Manual memory management (C/C++):** Fast and deterministic, but a single mistake causes double-frees, use-after-free vulnerabilities, or memory leaks.
- **Tracing garbage collection (Go, Java, Python):** Eliminates use-after-free, but adds heap overhead, runtime tracing pauses, and non-deterministic cleanup for non-memory resources.
- **Rust's Ownership (Affine Type System + RAII):** Enforces memory safety **at compile time** with **zero runtime garbage collector** and deterministic, scope-based cleanup.

## The Three Rules of Ownership

1. **Every value in Rust has a single owner** (a variable, struct field, or collection slot).
2. **There can only be one owner at a time.** Assigning or passing a non-`Copy` value transfers ("moves") ownership.
3. **When the owner goes out of scope, the value is automatically dropped** (its `Drop::drop` destructor runs and its heap memory is freed).

## What Happens in Memory

When you allocate a `String`, Rust stores a 24-byte header on the **stack** `(ptr, len, capacity)` pointing to UTF-8 bytes on the **heap**:

```rust
fn main() {
    let greeting = String::from("hello ownership"); // Allocates heap buffer
    {
        let inner = greeting; // Ownership MOVES to `inner`; `greeting` is now uninitialized
        println!("Inner owns: {inner} (len={}, cap={})", inner.len(), inner.capacity());
    } // `inner` leaves scope -> Drop::drop frees the heap buffer ONCE here.

    // Compile error: borrow of moved value `greeting`
    // println!("{greeting}");
}
```

Because `greeting` is invalidated at compile time the instant ownership moves to `inner`, a **double-free is structurally impossible** in safe Rust.

## Ownership Beyond Memory: File Handles, Locks, and Sockets

Ownership is not just about `malloc`/`free`. Any OS resource wrapped in a Rust struct follows the exact same RAII (Resource Acquisition Is Initialization) lifecycle:

```rust
use std::fs::File;
use std::io::{self, Write};

fn write_log(path: &str, line: &str) -> io::Result<()> {
    let mut file = File::create(path)?; // Acquires OS file descriptor
    writeln!(file, "{line}")?;
    Ok(())
    // `file` goes out of scope on BOTH normal return and early `?` error return,
    // automatically closing the OS file descriptor via File's Drop impl.
}
```

## Ownership Mental Model for C++ and Go Developers

| Concept | C++ | Go | Rust |
|---------|-----|----|------|
| Default assignment `let b = a;` | Deep copy (unless `std::move`) | Shallow copy of slice/map/pointer; GC tracks | **Move** (bitwise shallow copy + compile-time invalidation of `a`) |
| Moved-from variable | Still accessible (valid-but-unspecified state) | N/A | **Compile error** to read or drop `a` again |
| Deterministic destructor | Yes (`~T()`) | No (`defer` is per-function, not per-value) | Yes (`Drop::drop`), guaranteed at scope exit |
| Zero-cost safety | Manual / sanitizers | Runtime GC | Compile-time borrow checker |
