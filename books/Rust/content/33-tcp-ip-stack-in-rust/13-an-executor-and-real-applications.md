---
title: '13. An Executor and Real Applications'
---

# 13. An Executor and Real Applications

A sans-IO TCP stack is clean to test, but real applications—like an HTTP server or Redis clone—want `async fn handle(mut stream: TcpStream)` with `.read().await` and `.write().await`. Because our stack owns all sockets on a **single pinned thread** (share-nothing), we do not need Tokio's work-stealing scheduler or `Arc<Mutex<...>>`: a ~120-line **single-threaded `Future` executor** using `Rc<RefCell<Stack>>` bridges the stack directly to Rust's `async/await`!

## How the single-threaded reactor loop works

Each loop iteration executes three deterministic phases:
1. **Drain NIC / TAP RX**: Pull a batch of frames and call `stack.on_frame(now_ms, frame, &mut tx)`. Whenever a TCP connection receives new bytes, completes a handshake, or frees send-buffer space, the stack calls `waker.wake()` on the waiting task.
2. **Poll ready futures**: Pop task IDs from a `VecDeque<TaskId>` ready queue and call `Future::poll(cx)`. Tasks call `stream.read(&mut buf)` / `stream.write(&buf)` directly against `Rc<RefCell<Stack>>` with **zero atomic operations**.
3. **Run timers & flush TX**: Call `stack.on_tick(now_ms, &mut tx)` to fire RTO/persist/`TIME_WAIT` timers and transmit all queued Ethernet frames in one batch.

## Minimal single-threaded `TcpStream::read` future

```rust
use std::cell::RefCell;
use std::future::Future;
use std::pin::Pin;
use std::rc::Rc;
use std::task::{Context, Poll, Waker};

pub struct TcpStream {
    pub handle: usize,
    pub stack: Rc<RefCell<dyn SocketOps>>,
}

pub trait SocketOps {
    fn try_read(&mut self, handle: usize, buf: &mut [u8]) -> Option<usize>;
    fn register_read_waker(&mut self, handle: usize, waker: Waker);
}

impl TcpStream {
    pub fn read<'a>(&'a mut self, buf: &'a mut [u8]) -> ReadFuture<'a> {
        ReadFuture { stream: self, buf }
    }
}

pub struct ReadFuture<'a> {
    stream: &'a mut TcpStream,
    buf: &'a mut [u8],
}

impl<'a> Future for ReadFuture<'a> {
    type Output = usize;

    fn poll(mut self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Self::Output> {
        let this = self.as_mut().get_mut();
        let mut stack = this.stream.stack.borrow_mut();
        if let Some(n) = stack.try_read(this.stream.handle, this.buf) {
            return Poll::Ready(n);
        }
        // Register the current task's Waker so `on_frame` wakes us when bytes arrive.
        stack.register_read_waker(this.stream.handle, cx.waker().clone());
        Poll::Pending
    }
}
```

> [!TIP]
> Notice the **cancel safety** benefit: if a `select!` drops `ReadFuture` before bytes arrive, no bytes have been removed from the TCP receive ring buffer—the next `read().await` resumes cleanly without data loss (see [cancel safety](../16-async-await/05d-cancel-safety.md)).

## Reference materials

- [Building a tiny async runtime in Rust](../16-async-await/05e-tiny-async-runtime.md)
- [The `Future` trait and async basics](../16-async-await/01-the-future-trait-and-async-basics.md)
- [Cancel safety in async Rust](../16-async-await/05d-cancel-safety.md)
