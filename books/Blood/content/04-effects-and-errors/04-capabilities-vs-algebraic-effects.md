# Capabilities, Services & Algebraic Effects

Developers arriving from OCaml 5, Koka, Eff, or Scala's ZIO often ask how Blood's `needs { ... }`, `provide { ... }`, and `fails { ... }` relate to **algebraic effects and handlers**. Both traditions solve the same core problem—separating *what* an operation asks for from *how* the environment executes it—but they make different trade-offs around control flow and runtime cost.

## Two Perspectives on Effects

An **effect** is anything a function does beyond computing a return value from its arguments: reading a clock, writing a file, generating randomness, raising an error, or suspending a task.

- **Capability-passing services (Blood's `needs` / `provide`):** A function declares the services it depends on in `needs { ... }`. An enclosing `provide { ... }` block binds concrete `layer` implementations statically at compile time. Control flows in a normal call-and-return stack—there is no dynamic stack capture.
- **General algebraic effects & handlers:** A computation *performs* an abstract effect operation, suspending execution up to the nearest enclosing *handler*. The handler receives the operation arguments plus a **delimited continuation** (`resume`), which it may invoke once (tail-resumptive), zero times (abort/exception), or multiple times (backtracking/nondeterminism).

| Dimension | Blood (`needs` / `provide` / `fails`) | General Algebraic Effects (e.g. Koka, OCaml 5) |
| :--- | :--- | :--- |
| Dependency visibility | Explicit in function signature (`needs { ... }`) | Explicit in effect row or unchecked (OCaml 5) |
| Error aborting | Dedicated `fails { ... }` + `?` / `try` | Handler chooses not to call `resume` |
| Static dispatch | Zero-cost monomorphized / static calls | Often requires dynamic handler lookup or evidence passing |
| Multi-shot continuations | Not needed; model search/backtracking explicitly | Supported in multi-shot systems (with allocation cost) |
| Resource cleanup | Deterministic LIFO teardown + `defer`/`linear` | Requires careful interaction with multi-shot `resume` |

## Why Blood Splits `needs` and `fails`

In a full algebraic-effect system, exceptions, dependency injection, and coroutines are all unified under one handler mechanism. Blood deliberately separates them into orthogonal, zero-overhead primitives:

1. **Ambient-free capabilities (`needs` / `provide`):** A function that only declares `needs { Clock }` cannot touch the filesystem or network. Swapping `Clock.Live` for `Clock.Fixed` in a test changes the interpreter of the `Clock` effect without allocating closures or vtables.
2. **Typed aborting (`fails`):** Because failures never resume at the raise site, Blood compiles `fails { E }` to fast, stack-safe error returns that compose cleanly with `linear` values and `errdefer`.
3. **Structured suspension (`scope` / `fork`):** Concurrency is handled by structured task scopes (`Tasks.Live` vs. `Tasks.Deterministic`) rather than exposing raw untyped continuations to application code.

## Interpreting One Program Two Ways

Even without multi-shot continuations, capability-oriented design gives you the primary practical benefit of algebraic effects: **one pure domain function, multiple interpretations**.

```blood
service AuditLog {
    fn record(event: str)
}

layer AuditLog.Console: AuditLog {
    fn record(event: str) {
        std.io.println(event)
    }
}

layer AuditLog.Silent: AuditLog {
    fn record(_event: str) {
        // Intentional no-op for benchmarks or quiet runs
    }
}

fn transfer_units(amount: u64) -> u64 needs { AuditLog } fails { ZeroTransfer } {
    if amount == 0 {
        fail ZeroTransfer
    }
    AuditLog.record("transferred ${amount} units")
    amount
}

test "interpret the same business logic under different layers" {
    provide { AuditLog.Silent } {
        assert transfer_units(15)? == 15
    }
}
```

## When You Want Backtracking or Nondeterminism

If you are porting an algorithm that uses multi-shot algebraic effects (such as exploring every interleaving of two concurrent actors or searching a constraint tree):

- For **testing and state-space exploration**, use Blood's built-in `std.Tape` (seeded choice streams with shrinking) or `pkg/verify` (breadth-first exhaustive state exploration).
- For **application search algorithms**, represent the frontier explicitly with a `Vec` stack or queue. Explicit worklists are compatible with `Arena` allocation, `@budget` zero-allocation checks, and straightforward profiling.
