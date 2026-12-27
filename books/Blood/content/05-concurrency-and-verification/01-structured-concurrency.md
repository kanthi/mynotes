# Structured Concurrency & Deterministic Simulation

Blood replaces fire-and-forget background threads with **scoped structured concurrency**. Every concurrent task is bound to a lexical scope that waits for all of its child tasks to complete (or cancel cleanly) before returning, and `Task<T, E>` handles are `linear` so they can never be silently leaked.

![Structured Concurrency & Deterministic Simulation](../../images/diagram-structured-concurrency.svg)

## Core Structured Combinators

Blood's concurrency library (`std.tasks`) provides composable, scope-bounded primitives:

| Combinator | Behavior |
| :--- | :--- |
| `scope` | Runs child tasks created with `fork` and waits for every child to finish before exiting |
| `all` | Runs branches concurrently and collects all results (cancelling siblings if one fails) |
| `race` | Returns the first branch to complete, cancels all losing branches, and waits for them to stop |
| `race_ok` | Returns the first branch to succeed, cancelling remaining branches |
| `with_timeout` | Bounds an operation by a duration and cancels it cleanly on deadline expiry |

## Example: Racing Two Replicas Deterministically

In traditional languages, testing a timeout or hedged request requires real `sleep(40ms)` calls that make CI slow and flaky. In Blood, `std.tasks.Tasks` is a **service**—so production uses `PoolTasks` (real OS threads), while tests provide `std.tasks.Tasks.Deterministic` (virtual-time fibers):

```blood
test "the faster replica responds first" {
    provide { std.tasks.Tasks.Deterministic } {
        let source = race {
            { std.tasks.sleep(std.time.millis(40))?; "primary" },
            { std.tasks.sleep(std.time.millis(10))?; "replica" },
        }
        assert source == "replica"
    }
}
```

Trace what happens inside `blood test`:

1. Both branches start on the deterministic scheduler at virtual time `t = 0`.
2. Virtual time advances immediately to `t = 10ms`—zero real milliseconds are wasted sleeping.
3. The `"replica"` branch finishes first, winning the `race`.
4. Blood cancels the `"primary"` branch and waits for its cancellation and any `defer` blocks to unwind before `race` returns `"replica"`.

## Synchronization Primitives & Cross-Task Safety

For shared state across parallel tasks, `std.sync` provides:

- **`std.sync.Mutex`:** Accesses guarded state via `with` and `try_with` (which directly accept fallible `fails E` closures as of v0.0.21, replacing the removed `with_try`).
- **`std.sync.SingleFlight`:** Coalesces duplicate concurrent requests for the same `std.Shareable` key.
- **`Channel<T>` and `Shared<T>`:** Linear handles that enforce explicit handoff and release without silent drops.

On Apple platforms (v0.0.23+), Blood's synchronization layer builds on Apple's public `os_sync_wait_on_address` and `os_sync_wake_by_address_*` APIs.

> [!NOTE]
> **Hardened Task Lifecycle (v0.0.24):** Low-level raw `std.tasks.Tasks` lifecycle operations are restricted to `std`, the compiler, or local FFI packages with `needs { std.Unsafe }`. Regular application code should always use the structured combinators (`scope`, `all`, `race`, `with_timeout`).

## Next Steps

See how Blood automatically shrinks failing random inputs and exhaustively explores concurrent state machines in [Property Testing, Model Checking & `@budget`](02-property-testing-and-model-checking.md).
