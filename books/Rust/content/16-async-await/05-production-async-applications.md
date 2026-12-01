---
title: Production Async Applications
---

# Production Async Applications

Moving an async Rust service from a prototype to production requires solving five operational problems: **graceful shutdown**, **bounded concurrency**, **timeouts and cancellation**, **lock hygiene across `.await`**, and **structured observability**.

## 1. Graceful Shutdown with `CancellationToken` and `TaskTracker`

When Kubernetes or systemd sends `SIGTERM`, a production server must:

1. Stop accepting new connections.
2. Notify all background workers to drain in-flight work.
3. Wait (up to a shutdown deadline) for active tasks to flush buffers and close connections cleanly.

The `tokio-util` crate provides `CancellationToken` (hierarchical cancellation) and `TaskTracker` (waiting for spawned tasks to exit):

```rust
use std::time::Duration;
use tokio::signal;
use tokio::time::{sleep, timeout};
use tokio_util::sync::CancellationToken;
use tokio_util::task::TaskTracker;

async fn worker(id: usize, token: CancellationToken) {
    loop {
        tokio::select! {
            _ = token.cancelled() => {
                println!("worker {id}: draining and exiting");
                break;
            }
            _ = sleep(Duration::from_millis(100)) => {
                // Perform periodic work
            }
        }
    }
}

async fn run_service() {
    let token = CancellationToken::new();
    let tracker = TaskTracker::new();

    for id in 0..4 {
        let child_token = token.child_token();
        tracker.spawn(async move {
            worker(id, child_token).await;
        });
    }

    // Wait for Ctrl-C (or SIGTERM on Unix)
    let _ = signal::ctrl_c().await;
    token.cancel();

    // Stop accepting new tasks and wait with a hard drain budget
    tracker.close();
    if timeout(Duration::from_secs(10), tracker.wait()).await.is_err() {
        eprintln!("shutdown deadline exceeded; forcing exit");
    }
}
```

## 2. Lock Hygiene Across `.await` Points

Holding a `std::sync::MutexGuard` across `.await` fails to compile in multi-threaded Tokio because `MutexGuard` is `!Send`. Even worse, blindly switching to `tokio::sync::Mutex` can introduce subtle deadlocks and severe contention if you hold it across network I/O.

- **Default to `std::sync::Mutex` (or `parking_lot::Mutex`)** for in-memory state: lock, copy/mutate, and **drop the guard immediately** before any `.await`.
- **Use `tokio::sync::Mutex`** only when the protected resource itself requires `.await` while locked (such as a multiplexed connection handle), and keep the critical section as small as possible.
- **Better yet, use an actor task + `mpsc` channel:** One task exclusively owns the mutable state with **zero locks**, and callers send request messages with a `oneshot::Sender` reply channel.

## 3. Timeouts, Retries, and Jitter

Every external network call (HTTP, gRPC, database, Redis) must have an explicit timeout—an absent timeout turns a slow upstream into a file-descriptor leak that takes down your entire fleet.

- Wrap calls in `tokio::time::timeout(Duration::from_secs(5), fut)`.
- Retry **only idempotent operations** (or operations carrying an idempotency key) using exponential backoff with random jitter to prevent thundering herds.
- Enforce **bounded concurrency** at every ingress and egress boundary with `tokio::sync::Semaphore` or `tower::limit::ConcurrencyLimit`.

## 4. Preventing Task Leaks and Silent Panics

| Anti-Pattern | Failure Mode | Production Fix |
|--------------|--------------|----------------|
| Fire-and-forget `tokio::spawn(...)` ignoring `JoinHandle` | Panics and errors vanish; tasks outlive shutdown | Track with `TaskTracker` or `JoinSet` |
| Unbounded `mpsc::unbounded_channel()` | Memory grows until OOM under traffic spikes | Use bounded `mpsc::channel(N)` and shed load when full |
| Blocking `std::fs` / heavy CPU inside `async fn` | Starves Tokio worker threads; p99 latency spikes | Offload via `spawn_blocking` or a `rayon` pool |
| `#[tokio::main]` without instrumenting spans | Async logs interleave across tasks with no request ID | Use `tracing::Instrument` (`fut.instrument(span)`) |

## 5. Async-Aware Structured Tracing

Thread-local logging context breaks in async Rust because tasks hop between worker threads at every `.await`. Always use `tracing` with `.instrument(span)` instead of holding `span.enter()` across an `.await`:

```rust
use tracing::{info, info_span, Instrument};

async fn handle_request(req_id: u64) {
    let span = info_span!("http_request", req_id);
    async move {
        info!("started");
        tokio::task::yield_now().await;
        info!("finished");
    }
    .instrument(span)
    .await;
}
```
