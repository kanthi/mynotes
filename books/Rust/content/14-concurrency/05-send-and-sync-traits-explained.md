---
title: Send and Sync Traits Explained
---

# Send and Sync Traits Explained

Rust's claim of **fearless concurrency** is not magic in the runtime—it is enforced at compile time by two marker traits in `core::marker`: **`Send`** and **`Sync`**. Together with ownership and borrowing, they make data races a compile-time error in safe Rust.

## Formal Definitions

Both `Send` and `Sync` are **unsafe marker traits** with no methods:

- **`T: Send`** — Ownership of a value of type `T` can be safely transferred (moved) from one OS thread to another.
- **`T: Sync`** — It is safe for multiple threads to hold shared references (`&T`) to the same value concurrently.

There is an exact equivalence between the two:

> **`T` is `Sync` if and only if `&T` is `Send`.**

If sending an immutable reference `&T` to another thread cannot cause a data race (even when `T` uses interior mutability), then `T` is `Sync`.

![The Send and Sync Quadrant](../../images/diagram-send-sync-matrix.svg)

## Auto-Trait Rules: How the Compiler Derives Them

You almost never implement `Send` or `Sync` manually. Both are **auto traits**:

1. A struct or enum is automatically `Send` if **every one of its fields** is `Send`.
2. A struct or enum is automatically `Sync` if **every one of its fields** is `Sync`.
3. If even a single field is `!Send` (such as `Rc<T>` or `*mut u8`), the entire enclosing struct becomes `!Send`.

```rust
use std::rc::Rc;
use std::sync::{Arc, Mutex};

struct ThreadSafeConfig {
    name: String,            // Send + Sync
    retries: Arc<Mutex<u32>>, // Send + Sync
}

struct LocalOnlyCache {
    entries: Rc<Vec<String>>, // !Send + !Sync
}

// Compile-time assertions you can put in tests to lock in API guarantees:
fn assert_send_sync<T: Send + Sync>() {}

fn main() {
    assert_send_sync::<ThreadSafeConfig>();
    // Uncommenting the line below fails at compile time:
    // assert_send_sync::<LocalOnlyCache>();
}
```

## Deep Dive Into All Four Quadrants

### 1. `Send + Sync`: The Default for Pure Data and Synchronized Types

Primitives (`i32`, `bool`), owned collections (`String`, `Vec<T>` when `T: Send + Sync`), atomics (`AtomicU64`), and locks (`Mutex<T>` when `T: Send`, `RwLock<T>` when `T: Send + Sync`) live here.

Notice a subtle and powerful rule:

- `Mutex<T>` is `Sync` even when `T` is **only `Send`** (not `Sync`). Why? Because the mutex guarantees exclusive access—only one thread can touch `T` at a time, so wrapping a `Send + !Sync` type like `RefCell<u32>` or `mpsc::Sender<T>` in a `Mutex` safely makes it `Sync`.
- By contrast, `RwLock<T>` requires `T: Send + Sync` to be `Sync`, because multiple reader threads can hold `&T` simultaneously.

### 2. `Send + !Sync`: Single-Threaded Interior Mutability

`Cell<T>`, `RefCell<T>`, `UnsafeCell<T>`, and `std::sync::mpsc::Sender<T>` can be **moved** to another thread (nobody else has a reference to them during the move), so they are `Send`.

However, they are **`!Sync`** because two threads holding `&RefCell<T>` could simultaneously mutate the non-atomic borrow counter, causing undefined behavior.

### 3. `!Send + Sync`: Thread-Bound Guards

`std::sync::MutexGuard<'_, T>` is the classic example of `!Send + Sync`:

- On POSIX systems (`pthread_mutex_unlock`), unlocking a mutex from a **different OS thread** than the one that locked it is undefined behavior. Therefore, `MutexGuard` cannot be moved to another thread (`!Send`).
- Sharing `&MutexGuard<'_, T>` across threads (e.g., via `std::thread::scope`) only allows reading `&T` while the original thread keeps holding and eventually drops the guard, so `MutexGuard<'_, T>` is `Sync` whenever `T: Sync`.

This is also why holding a `std::sync::MutexGuard` across an `.await` point in a multi-threaded Tokio runtime fails to compile: the generated `Future` captures the `!Send` guard and can no longer be migrated between worker threads.

### 4. `!Send + !Sync`: Non-Atomic Sharing and Raw Pointers

- **`Rc<T>` and `Weak<T>`:** Cloning or dropping an `Rc` increments/decrements a plain `Cell<usize>` counter without atomic instructions. Sending a clone to another thread would race on that counter. Use `Arc<T>` across threads.
- **Raw pointers (`*const T`, `*mut T`):** The compiler marks raw pointers `!Send` and `!Sync` as a **safety lint**, not because pointers cannot cross threads, but because the compiler cannot verify what the pointer aliases. Any custom smart pointer or FFI handle wrapping a raw pointer must explicitly opt in with `unsafe impl`.

## Opting Out and Opting In Safely

### Opting Out Without Unstable Negative Impls

To guarantee a type is never sent across threads (for example, a handle bound to thread-local OpenGL or UI state), include a zero-sized `PhantomData<Rc<()>>` or `PhantomData<*const ()>` field:

```rust
use std::marker::PhantomData;
use std::rc::Rc;

pub struct MainThreadToken {
    _not_send_sync: PhantomData<Rc<()>>,
}

impl MainThreadToken {
    pub fn acquire_on_main_thread() -> Self {
        Self {
            _not_send_sync: PhantomData,
        }
    }
}
```

### Opting In with `unsafe impl Send` / `unsafe impl Sync`

When wrapping an FFI pointer or custom allocator whose C documentation guarantees thread safety, document the exact safety invariant above the `unsafe impl`:

```rust
use std::ptr::NonNull;

pub struct OwnedFfiBuffer {
    ptr: NonNull<u8>,
    len: usize,
}

// SAFETY: OwnedFfiBuffer exclusively owns the allocation at `ptr` and no other
// pointer aliases it; freeing it from another thread is valid in this allocator.
unsafe impl Send for OwnedFfiBuffer {}

// SAFETY: Shared references `&OwnedFfiBuffer` only allow immutable byte reads
// and never mutate the underlying buffer.
unsafe impl Sync for OwnedFfiBuffer {}

impl OwnedFfiBuffer {
    pub fn as_slice(&self) -> &[u8] {
        // SAFETY: `ptr` is valid for `len` initialized bytes for `&self`.
        unsafe { std::slice::from_raw_parts(self.ptr.as_ptr(), self.len) }
    }
}
```

## Summary Checklist for Debugging `Send`/`Sync` Errors

1. Read the compiler's `note: required because it appears within the type ...` chain from bottom to top to find the exact offending field or local variable.
2. Replace `Rc<T>` with `Arc<T>`, and `RefCell<T>` with `Mutex<T>` or `RwLock<T>` when crossing threads.
3. In async code, drop `std::sync::MutexGuard` inside a tight `{ ... }` block **before** hitting `.await`, or switch to `tokio::sync::Mutex` only when you truly must hold the lock across I/O.
4. For `Box<dyn Error>`, use `Box<dyn Error + Send + Sync + 'static>` so errors can cross `tokio::spawn` and `std::thread::spawn` boundaries.
