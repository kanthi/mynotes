---
title: Running Async Code with Tokio
---

# Running Async Code with Tokio

Rust's standard library defines the `Future` trait and `async`/`await` syntax, but intentionally ships **no async runtime**. To drive futures to completion, schedule thousands of concurrent tasks, and multiplex sockets/timers via `epoll`, `kqueue`, or IOCP, you pair Rust with a runtime—most commonly **Tokio**.

## Architecture of the Tokio Runtime

Tokio consists of three cooperating subsystems:

1. **Executor (Scheduler):** Runs tasks on either a **multi-threaded work-stealing thread pool** (default, one worker thread per CPU core) or a **current-thread** single-threaded scheduler (`flavor = "current_thread"`).
2. **Reactor (I/O Driver):** Wraps `mio` (`epoll` on Linux, `kqueue` on macOS/BSD, IOCP on Windows) to park tasks waiting on sockets and wake them only when the OS signals readiness.
3. **Timer Wheel:** Hierarchical hashed timer wheel providing O(1) scheduling for `tokio::time::sleep` and `tokio::time::timeout`.

## Structured Concurrency Patterns

### `tokio::spawn` vs `tokio::join!` vs `tokio::select!`

| Primitive | Execution | Error / Cancellation Behavior | Requires `Send + 'static`? |
|-----------|-----------|-------------------------------|----------------------------|
| `tokio::join!(a, b)` | Concurrent on the **same task** | Waits for all branches | No (borrows locals freely) |
| `tokio::try_join!(a, b)` | Concurrent on the **same task** | Cancels remaining branches on first `Err` | No |
| `tokio::select! { ... }` | Races branches on the **same task** | First branch to finish wins; losers are dropped | No (watch cancel safety!) |
| `tokio::spawn(fut)` | Independent task across **worker threads** | Returns `JoinHandle<T>`; detaches if handle dropped | **Yes** (`Send + 'static`) |
| `JoinSet::spawn` | Dynamic group of spawned tasks | Aborts all remaining tasks when `JoinSet` is dropped | **Yes** (`Send + 'static`) |

### Complete Runnable Example: Bounded Concurrency with `JoinSet` and `Semaphore`

Spawning an unbounded task per item can exhaust file descriptors or overwhelm downstream databases. Pair `tokio::task::JoinSet` with `tokio::sync::Semaphore` and `tokio::time::timeout`:

```rust
use std::sync::Arc;
use std::time::Duration;
use tokio::sync::Semaphore;
use tokio::task::JoinSet;
use tokio::time::{sleep, timeout};

async fn fetch_job(id: usize) -> Result<String, String> {
    sleep(Duration::from_millis(25 * (id as u64 % 4 + 1))).await;
    Ok(format!("job-{id} ok"))
}

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let max_in_flight = Arc::new(Semaphore::new(4));
    let mut set = JoinSet::new();

    for id in 0..12 {
        let permit = max_in_flight.clone().acquire_owned().await?;
        set.spawn(async move {
            // Permit is held for the lifetime of this task and released on drop
            let _permit = permit;
            timeout(Duration::from_millis(200), fetch_job(id))
                .await
                .map_err(|_| format!("job-{id} timed out"))?
        });
    }

    let mut completed = 0;
    while let Some(res) = set.join_next().await {
        match res? {
            Ok(msg) => {
                completed += 1;
                println!("{msg}");
            }
            Err(err) => eprintln!("failed: {err}"),
        }
    }
    assert_eq!(completed, 12);
    Ok(())
}
```

## The Golden Rule: Never Block the Async Executor

Tokio worker threads are cooperative: a task yields control only at `.await` points. Calling `std::thread::sleep`, `std::fs::read`, synchronous DNS, or heavy CPU hashing directly inside an `async fn` **starves** every other task queued on that worker thread.

- **For blocking I/O or short sync calls:** offload to Tokio's dedicated blocking thread pool with `tokio::task::spawn_blocking(move || ...)`.
- **For sustained CPU-bound parallelism** (image encoding, compression, ML inference): bridge to a dedicated `rayon` pool over a `tokio::sync::oneshot` channel so compute work never contends with Tokio's I/O workers.

```rust
use tokio::task;

async fn hash_payload(bytes: Vec<u8>) -> Result<u64, task::JoinError> {
    task::spawn_blocking(move || {
        // CPU-heavy loop runs on the blocking pool, not an async I/O worker
        bytes.iter().fold(0u64, |acc, &b| acc.wrapping_mul(31).wrapping_add(b as u64))
    })
    .await
}
```

## Choosing the Right Tokio Channel

| Channel | Pattern | Typical Use |
|---------|---------|-------------|
| `tokio::sync::oneshot` | Single producer, single consumer, 1 value | Returning a result from a spawned actor or `rayon` job |
| `tokio::sync::mpsc` | Multi-producer, single consumer (bounded!) | Actor mailboxes, work queues with backpressure |
| `tokio::sync::broadcast` | Multi-producer, multi-consumer | Shutdown signals, pub/sub fan-out |
| `tokio::sync::watch` | Single producer, multi-consumer (latest value only) | Hot-reloaded config, health state, graceful shutdown flags |

## Rust 2024 Edition Note: Async Closures

Starting with **Rust 2024 edition** (Rust 1.85+), native **async closures** (`async |x| { ... }`) implement the `AsyncFn`, `AsyncFnMut`, and `AsyncFnOnce` traits. Unlike the older `|x| async move { ... }` workaround, true async closures can return futures that borrow from the closure's captured environment—dramatically reducing `Arc::clone` boilerplate in higher-order async utilities.
