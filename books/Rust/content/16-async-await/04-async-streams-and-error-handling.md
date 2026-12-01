---
title: Async Streams and Error Handling
---

# Async Streams and Error Handling

If `Future` is the asynchronous counterpart to a single value `T`, then **`Stream`** is the asynchronous counterpart to `Iterator`: it yields a sequence of zero or more values over time, suspending between items while waiting for network frames, database rows, or channel messages.

## The `Stream` Trait

`futures_core::Stream` (and `tokio_stream::Stream`) mirrors `Iterator::next`, except it takes `Pin<&mut Self>` and `Context` and returns `Poll<Option<Self::Item>>`:

```rust
use std::pin::Pin;
use std::task::{Context, Poll};

pub trait Stream {
    type Item;

    fn poll_next(
        self: Pin<&mut Self>,
        cx: &mut Context<'_>,
    ) -> Poll<Option<Self::Item>>;
}
```

Three possible outcomes on each poll:

- `Poll::Pending` — Not ready yet; the stream registered `cx.waker()` and will wake the task when the next item arrives.
- `Poll::Ready(Some(item))` — Produced the next item; poll again to advance.
- `Poll::Ready(None)` — Stream is exhausted (terminated).

## Consuming Streams with `while let` and Combinators

Because `Stream` is not yet in `for` loop syntax, you consume streams with `StreamExt::next().await` or adaptors like `map`, `filter`, `buffer_unordered`, and `chunks_timeout`:

```rust
use futures::stream::{self, StreamExt, TryStreamExt};

async fn process_item(n: u32) -> Result<u32, String> {
    if n == 0 {
        return Err("zero is invalid".into());
    }
    Ok(n * 10)
}

#[tokio::main]
async fn main() -> Result<(), String> {
    // Run up to 4 async operations concurrently, collecting results and
    // short-circuiting immediately on the first Err.
    let results: Vec<u32> = stream::iter([1, 2, 3, 4, 5, 6])
        .map(process_item)
        .buffer_unordered(4)
        .try_collect()
        .await?;

    assert_eq!(results.len(), 6);
    Ok(())
}
```

### `buffered(n)` vs. `buffer_unordered(n)`

- **`buffered(n)`** polls up to `n` futures concurrently and yields results in their **original input order** (head-of-line blocking if item 1 is slow).
- **`buffer_unordered(n)`** yields each result **as soon as it finishes**, maximizing throughput when output order does not matter.

## Backpressure: Why Bounded Channels Beat Unbounded Queues

An async stream naturally applies **pull-based backpressure**: if the consumer stops calling `.next().await`, the producer stops being polled. The moment you insert an `unbounded_channel()` between a fast producer and a slow consumer, you break backpressure and invite unbounded memory growth (OOM).

Always prefer `tokio::sync::mpsc::channel(capacity)` wrapped in `tokio_stream::wrappers::ReceiverStream`:

```rust
use tokio::sync::mpsc;
use tokio_stream::wrappers::ReceiverStream;
use tokio_stream::StreamExt;

async fn bounded_pipeline() -> Vec<usize> {
    let (tx, rx) = mpsc::channel(8); // Backpressure kicks in after 8 buffered items

    tokio::spawn(async move {
        for i in 0..32 {
            // Suspends here if consumer falls behind by 8 items
            if tx.send(i).await.is_err() {
                break; // Consumer dropped; stop producing cleanly
            }
        }
    });

    let mut stream = ReceiverStream::new(rx);
    let mut out = Vec::new();
    while let Some(item) = stream.next().await {
        out.push(item);
    }
    out
}
```

## Error Handling in Async Code

Async error handling follows the same `Result` + `?` rules as synchronous Rust, with three important production caveats:

1. **Require `Send + Sync + 'static` on boxed errors:** `Box<dyn std::error::Error>` is `!Send`, so it cannot cross `tokio::spawn`. Use typed errors via `thiserror` (in libraries) or `anyhow::Error` (in applications), both of which are `Send + Sync + 'static`.
2. **Distinguish task panics (`JoinError`) from domain errors (`Result<T, E>`):** `tokio::spawn` catches panics inside tasks and returns `Result<T, JoinError>`. Always inspect `handle.await`—dropping a `JoinHandle` silently swallows both panics and `Err` values!
3. **Avoid `?` inside `tokio::select!` without cancel-safety awareness:** If a branch cancels mid-flight, make sure any partial state (e.g., bytes read from a socket or a half-committed transaction) is either buffered outside the future or cleanly rolled back on drop.
