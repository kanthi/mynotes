# Service Architecture & Layer Composition

In larger applications, services rarely stand alone: an HTTP handler needs a domain repository, the repository needs SQL and a clock, and SQL needs a filesystem or in-memory store. Blood's `service` / `layer` / `provide` model scales cleanly from a single test helper to a multi-tier backend architecture—with **compile-time topological wiring and deterministic LIFO teardown**.

![Service Layer Composition & LIFO Teardown](../../images/diagram-layer-composition.svg)

## How `provide` Resolves a Dependency Graph

When you open a `provide { LayerA, LayerB, LayerC } { ... }` block, the Blood compiler performs four static checks before generating any machine code:

1. **Topological ordering:** If `LayerC` declares `needs { ServiceB }` and `LayerB` declares `needs { ServiceA }`, the compiler initializes `LayerA` first, then `LayerB`, then `LayerC`—regardless of the order you wrote them in `provide`.
2. **Cycle rejection:** Cyclic layer dependencies fail at compile time rather than deadlocking or panicking at startup.
3. **Completeness (`missing_provider`):** Every service required transitively by any call inside the block must be satisfied by an enclosing `provide` or propagated in the current function's `needs { ... }` row.
4. **LIFO teardown:** When execution leaves the `provide` block (normally or via `?`/`return`), stateful layers drop in strict reverse initialization order (`LayerC`, then `LayerB`, then `LayerA`).

## Composing Multi-Layer Domain Services

Here is a runnable two-layer architecture where an `AuditLog` service builds on `std.sys.Fs` and `std.sys.Clock`, and a `Billing` service builds on `AuditLog`:

```blood
service AuditLog {
    fn record(event: str) -> () fails { std.sys.IoError }
}

layer AuditLog.File: AuditLog
    needs { std.sys.Fs, std.sys.Clock }
{
    fn record(event: str) -> () fails { std.sys.IoError } {
        let ts = std.sys.Clock.now()
        std.sys.Fs.write_atomic("/audit.log", "${ts}:${event}".as_bytes())?
    }
}

fn charge_customer(customer: str, cents: u64) -> ()
    needs { AuditLog }
    fails { std.sys.IoError }
{
    AuditLog.record("charge:${customer}:${cents}")?
}

test "multi-layer composition with MemFs and Fixed Clock" {
    provide { std.sys.MemFs, std.sys.Clock.Fixed, AuditLog.File } {
        charge_customer("acme", 4900)?
        assert std.sys.Fs.read_text("/audit.log")? == "0:charge:acme:4900"
    }
}
```

Notice how clean `charge_customer` stays:

- It declares only `needs { AuditLog }`—it does not know or care whether `AuditLog` writes to disk, memory, SQLite, or a remote collector.
- In tests, swapping `std.sys.MemFs` and `std.sys.Clock.Fixed` tests the **real `AuditLog.File` layer** end-to-end without touching the OS filesystem.

## Designing Clean Error Boundaries (`fails`)

Keep your `fails { ... }` rows narrow and semantic:

- **Translate low-level errors at layer boundaries:** A storage layer can catch `std.sys.IoError` and map it to a domain error (such as `StoreError.Unavailable` or `NotFound`) so high-level handlers never leak internal filesystem errors.
- **Handle errors exhaustively:** Use `try { ... } catch { ... }` when you need to branch on specific error variants, `try expr` when you want to inspect `.Ok` / `.Err` in an assertion, and `??` when a clean fallback default exists.
- **Avoid leaking payloads from `main`:** Since v0.0.23, uncaught errors exiting `pub fn main()` print only the error type name; log structured context explicitly via `std.log` before returning if operators need diagnostic fields.

## Next Steps

Combine `provide` with virtual-time concurrency and exhaustive state-space verification in [Part 5: Structured Concurrency & Built-In Verification](../05-concurrency-and-verification/01-structured-concurrency.md).
