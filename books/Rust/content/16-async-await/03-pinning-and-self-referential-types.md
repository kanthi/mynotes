---
title: Pinning and Self-Referential Types
---

# Pinning and Self-Referential Types

`Pin<P>` is one of the most misunderstood types in Rust, yet its purpose is concrete: it **prevents a value from being moved in memory** once it has been pinned. Without `Pin`, zero-cost `async`/`await` state machines—which hold references to their own local variables across `.await` points—would be memory-unsafe.

## Why Async State Machines Are Self-Referential

Consider this ordinary `async fn`:

```rust
async fn read_and_process(conn: &mut Connection) {
    let mut buf = [0u8; 64];
    let slice: &mut [u8] = &mut buf[..]; // borrows `buf`!
    conn.read_exact(slice).await;        // suspends here with `slice` still live!
}
```

When `rustc` compiles this function into an anonymous `enum` implementing `Future`, both `buf` and `slice` live inside the **same struct**: `slice` contains a raw pointer pointing directly at the address of `buf` inside the future itself.

In ordinary Rust, every value is freely movable via `memcpy` (`let b = a;`, `mem::swap`, `Vec::push` reallocation). If you moved that suspended future from address `0x1000` to `0x2000`, `buf` would move to `0x2000`, while `slice` would still point at `0x1000`—an instant **use-after-free**.

![Why Pin Exists: Self-Referential Async State Machines](../../images/diagram-pin-self-referential.svg)

## How `Pin<P>` Solves the Problem

`Pin<P>` wraps a **pointer type** `P` (such as `&mut T`, `Box<T>`, or `Arc<T>`), not `T` itself. Its contract is simple:

- If `T` is **`!Unpin`** (like compiler-generated async futures or any struct containing `PhantomPinned`), `Pin<P>` refuses to hand out a plain `&mut T` in safe code.
- Because you cannot obtain `&mut T`, you cannot pass `T` to `std::mem::swap`, `std::mem::replace`, or `std::mem::take`.
- **The Drop Guarantee:** Once a `!Unpin` value is pinned, its memory cannot be invalidated or repurposed until `Drop::drop(&mut T)` finishes running.

### What Is `Unpin`?

`Unpin` is an **auto trait** implemented by almost every normal Rust type (`i32`, `String`, `Vec<T>`, `Box<T>`, even `Pin<Box<T>>`!).

- If `T: Unpin`, pinning is a no-op: `Pin<&mut T>` can freely convert back to `&mut T` via `Pin::get_mut`.
- A type opts out of `Unpin` by containing `std::marker::PhantomPinned` (which compiler-generated `async` blocks include automatically).
- Note that `Pin<Box<F>>` **is `Unpin`** even when `F: !Unpin`: moving the `Box` pointer on the stack does not move the heap-allocated `F`!

## Stack Pinning vs. Heap Pinning

Since Rust 1.68+, `std::pin::pin!` provides safe, zero-allocation stack pinning without external crates:

```rust
use std::future::Future;
use std::pin::{Pin, pin};
use std::task::{Context, Poll, Waker};

async fn compute() -> u32 {
    42
}

fn block_on_simple<F: Future>(fut: F) -> F::Output {
    // Pins `fut` on the stack and shadows the binding so the original
    // unpinned `fut` can never be accessed or moved again.
    let mut pinned: Pin<&mut F> = pin!(fut);

    let waker = Waker::noop();
    let mut cx = Context::from_waker(&waker);

    loop {
        match pinned.as_mut().poll(&mut cx) {
            Poll::Ready(val) => return val,
            Poll::Pending => std::hint::spin_loop(),
        }
    }
}

fn main() {
    // 1. Stack pinning (zero heap allocation, cannot be returned from function)
    assert_eq!(block_on_simple(compute()), 42);

    // 2. Heap pinning (returns an owned, Unpin Pin<Box<dyn Future>>)
    let boxed: Pin<Box<dyn Future<Output = u32>>> = Box::pin(compute());
    assert_eq!(block_on_simple(boxed), 42);
}
```

### When to Choose Stack vs. Heap Pinning

| Method | Allocation | Can Return / Store in Struct? | Typical Use |
|--------|------------|-------------------------------|-------------|
| `std::pin::pin!(fut)` | None (stack) | No (tied to current stack frame) | Polling a future in a loop (`tokio::select!`), local executors |
| `Box::pin(fut)` | 1 heap alloc | **Yes** (`Pin<Box<F>>: Unpin`) | Recursive `async fn`, `dyn Future` trait objects, storing futures in structs |

## Building a Self-Referential Struct Safely

Here is a minimal self-referential struct using `PhantomPinned` that demonstrates why `Pin<&mut Self>` is required before initializing the internal pointer:

```rust
use std::marker::PhantomPinned;
use std::pin::{Pin, pin};
use std::ptr::NonNull;

struct SelfRef {
    data: String,
    // Points to `self.data` once initialized; never dereferenced until pinned
    slice: Option<NonNull<String>>,
    _pin: PhantomPinned,
}

impl SelfRef {
    fn new(text: &str) -> Self {
        Self {
            data: text.to_owned(),
            slice: None,
            _pin: PhantomPinned,
        }
    }

    fn init(self: Pin<&mut Self>) {
        // SAFETY: We do not move `self`, only write to the `slice` field.
        let this = unsafe { self.get_unchecked_mut() };
        this.slice = Some(NonNull::from(&this.data));
    }

    fn data_via_ptr(self: Pin<&Self>) -> &str {
        let ptr = self.slice.expect("init() must be called first");
        // SAFETY: `self` is pinned, so `self.data` has not moved since `init()`.
        unsafe { ptr.as_ref().as_str() }
    }
}

fn main() {
    let mut s = pin!(SelfRef::new("pinned in place"));
    s.as_mut().init();
    assert_eq!(s.as_ref().data_via_ptr(), "pinned in place");
}
```

## Pin Projection in Custom Futures

When you write a wrapper `Future` struct (like a `Timeout<F>` combinator), `poll(self: Pin<&mut Self>, cx: &mut Context<'_>)` gives you a pinned wrapper, and you need `Pin<&mut F>` for the inner future field. That operation is called **pin projection**.

Writing manual `unsafe` pin projections is error-prone (it requires checking `Unpin`, `Drop`, and `#[repr(packed)]` invariants). In production code, use **`pin-project-lite`** (zero proc-macro compile cost) or **`pin-project`**:

```rust
use std::future::Future;
use std::pin::Pin;
use std::task::{Context, Poll};
use std::time::Instant;

// Conceptual equivalent of what `pin_project_lite::pin_project!` generates safely:
pub struct TimedFuture<F> {
    start: Option<Instant>, // Unpin field -> accessed as `&mut Option<Instant>`
    inner: F,               // Structurally pinned -> accessed as `Pin<&mut F>`
}

impl<F: Future> Future for TimedFuture<F> {
    type Output = (F::Output, std::time::Duration);

    fn poll(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Self::Output> {
        // SAFETY: `inner` is never moved out; `start` is Unpin.
        let this = unsafe { self.get_unchecked_mut() };
        let start = *this.start.get_or_insert_with(Instant::now);
        // SAFETY: `self` is pinned and TimedFuture does not implement Unpin when F: !Unpin.
        let inner = unsafe { Pin::new_unchecked(&mut this.inner) };
        match inner.poll(cx) {
            Poll::Ready(out) => Poll::Ready((out, start.elapsed())),
            Poll::Pending => Poll::Pending,
        }
    }
}
```
