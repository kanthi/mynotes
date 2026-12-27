# Typed Effects: `needs`, `fails`, `service` & `provide`

In most languages, a function signature like `fn save_note(path: str, body: [u8]) -> u64` hides its real contract: does it touch the disk? Read the system clock? Make a network call? In Blood, every external capability and recoverable error is **part of the function's type signature**:

```blood
fn f(x: T) -> U needs { S1, S2 } fails { E1, E2 }
```

The return type comes first, followed by `needs { ... }` (the services the function requires) and `fails { ... }` (the typed errors it can raise).

![Typed Effects & Static Service Wiring](../../images/diagram-effects-provide.svg)

## Zero-Cost Compile-Time Service Wiring

Unlike runtime dependency-injection containers or `Arc<dyn Trait>` dynamic dispatch in Rust and Go, Blood resolves `provide { ... }` wiring **statically at compile time**:

- **Dependency ordering:** The compiler topologically sorts layer dependencies and rejects cycles.
- **Exhaustive wiring:** Calling a function without providing one of its `needs` services fails at compile time with `missing_provider` (or `service_wiring`). Duplicate providers in the same scope are rejected.
- **Deterministic LIFO teardown:** Stateful layers drop in strict reverse order when their `provide` block exits.
- **Zero vtable tax:** Calls to service operations compile directly to static calls against the provided layer.

## Reading & Swapping Built-In Services (`std.sys.Fs`, `std.sys.Clock`)

Here is a complete runnable example from the official Blood README. `page_size` declares `needs { std.sys.Fs }`, so it cannot silently read the clock or open a network socket. In the test, `provide { std.sys.MemFs }` binds an in-memory filesystem for that lexical scope:

```blood
fn page_size() -> u64 needs { std.sys.Fs } {
    let text = std.sys.Fs.read_text("page_size.txt") ?? ""
    std.num.parse_u64(text.trim()) ?? 25
}

test "read the page size from a file" {
    provide { std.sys.MemFs } {
        std.sys.write_text("page_size.txt", "50\n")?
        assert page_size() == 50
    }
}

test "fall back to default when file is missing" {
    provide { std.sys.MemFs } {
        assert page_size() == 25
    }
}
```

Paste both tests into `main.blood` and run `blood test`. Neither test touches your real disk, neither needs a temporary directory, and both run in microseconds.

## Defining Custom `service` and `layer` Types

You are not limited to standard library services. Any domain boundary—a user repository, payment gateway, email sender, or feature-flag store—can be modeled as a `service` with multiple `layer` implementations:

```blood
struct User {
    id: i64,
    name: str,
}

service Users {
    fn get(id: i64) -> User
}

layer Users.Live: Users {
    fn get(id: i64) -> User {
        User { id, name: "Ada" }
    }
}

layer Users.Stub: Users {
    fn get(id: i64) -> User {
        User { id, name: "Test User" }
    }
}

fn greet_user(id: i64) -> str needs { Users } {
    let u = Users.get(id)
    "Hello, ${u.name}!"
}

test "swap domain service layers with provide" {
    provide { Users.Live } {
        assert greet_user(1) == "Hello, Ada!"
    }
    provide { Users.Stub } {
        assert greet_user(1) == "Hello, Test User!"
    }
}
```

## Typed Failures (`fails`), `?`, `??`, and `try`

Recoverable errors live in the `fails { ... }` row rather than wrapping every return value in nested `Result` types:

- Propagate an error to the caller with `?` (the caller must include that error in its `fails` row, or handle it).
- Provide a default value on failure with `??`.
- Capture an error as a value with `try expr` (returning a `Result`-like value testable with `is .Err` or `is .Ok`) or handle it exhaustively with `try { ... } catch { ... }`.

> [!NOTE]
> **Uncaught `main` Errors (v0.0.23+):** If `pub fn main()` exits with an uncaught error from its `fails` row, Blood prints only the error type name (not internal payload fields) to avoid accidentally leaking sensitive data to stderr.

## Next Steps

Put typed effects into practice with atomic writes, fixed clocks, and deterministic disk-fault injection in [Tutorial: Testing Without Mocks & Fault Injection](02-testing-without-mocks.md).
