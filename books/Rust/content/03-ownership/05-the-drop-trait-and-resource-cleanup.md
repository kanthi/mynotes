---
title: The Drop Trait and Resource Cleanup
---

# The `Drop` Trait and Resource Cleanup

The `Drop` trait lets a type run deterministic cleanup code immediately before its memory is reclaimed. This powers Rust's RAII guarantees: releasing `MutexGuard` locks, closing `File` descriptors, flushing `BufWriter` buffers, and decrementing `Arc` reference counts.

## Exact Drop Order Rules

Rust's drop order is **strictly specified** (not implementation-defined):

1. **Local variables in a block** are dropped in **reverse declaration order** (LIFO — last declared, first dropped).
2. **Struct and tuple fields** are dropped in **declaration order** (top to bottom) **after** the struct's own `Drop::drop(&mut self)` method finishes.
3. **Temporary values** are dropped at the end of their enclosing statement—except in **Rust 2024 edition**, where temporaries in `if let` scrutinees and tail expressions have tightened, more predictable drop scopes so locks do not accidentally stay held across an `else` branch!

```rust
struct Guard(&'static str);

impl Drop for Guard {
    fn drop(&mut self) {
        println!("dropping {}", self.0);
    }
}

struct Pair {
    first: Guard,
    second: Guard,
}

impl Drop for Pair {
    fn drop(&mut self) {
        println!("dropping Pair itself");
    }
}

fn main() {
    let _a = Guard("local A");
    let _b = Guard("local B");
    let _pair = Pair {
        first: Guard("field 1"),
        second: Guard("field 2"),
    };
    // Output order:
    // 1. dropping Pair itself
    // 2. dropping field 1
    // 3. dropping field 2
    // 4. dropping local B
    // 5. dropping local A
}
```

## Early Cleanup with `std::mem::drop`

You cannot call `value.drop()` directly (doing so would cause a double-drop when the variable leaves scope). Instead, call `std::mem::drop(value)`, whose entire implementation is literally:

```rust
pub fn drop<T>(_x: T) {}
```

It simply takes ownership of `value` by move and immediately ends its scope—ideal for releasing a `MutexGuard` before doing slow I/O or hitting an `.await` point.

## `ManuallyDrop`, `mem::forget`, and Why Leaks Are Safe

In Rust, **leaking memory is considered memory-safe** (not UB). Calling `std::mem::forget(x)` or creating an `Rc` reference cycle prevents `Drop::drop` from ever running.

- Never rely on `Drop` running as a *memory safety* guarantee unless the value is pinned (the `Pin` drop guarantee) or scoped inside a closure you control (like `std::thread::scope`).
- Use **`ManuallyDrop<T>`** in low-level data structures (like `Vec` or custom unions) when you need explicit control over *when* and *in what order* a field's destructor runs.

## Fallible Cleanup and Panicking in `Drop`

`Drop::drop(&mut self)` returns `()` and cannot return a `Result`. For resources whose cleanup can fail (like flushing a buffered file to disk):

1. Provide an explicit `pub fn finish(self) -> io::Result<()>` method that consumes `self`, flushes, and returns any I/O error.
2. In `Drop::drop`, attempt a best-effort flush and ignore or log errors—**never `panic!` inside `Drop`** if the thread might already be unwinding from another panic, because a double-panic immediately **aborts the entire process**.
