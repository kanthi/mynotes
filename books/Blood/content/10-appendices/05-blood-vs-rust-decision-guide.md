# Blood vs. Rust: Practical Decision Guide

Blood and Rust share a similar goal—fast, garbage-collector-free native binaries with memory safety—but they sit at very different points in maturity and make deliberately different trade-offs around ergonomics, effects, and stability.

## Which Should You Choose?

| Project Type | Recommendation | Rationale |
| :--- | :--- | :--- |
| **Production service customers rely on** | **Rust** | Strong backward-compatibility guarantees, mature crate ecosystem, and audited cryptography/TLS (`rustls`, `ring`) |
| **Personal CLI, internal tool, or weekend project** | **Blood** | Fast iteration, no lifetime-annotation syntax, built-in `MemFs`/`Clock.Fixed` testing without mocks, batteries-included CLI/SQL/HTTP packages |
| **Rewriting a working Rust app** | **Keep the Rust app** | Never rewrite working production code for a pre-alpha language; if chasing speed on one bottleneck, benchmark a single isolated workload first |
| **Protocol simulation, verification & learning** | **Blood** | Built-in `std.Tape` shrinking, `pkg/verify` finite-state model checking, and `Tasks.Deterministic` make correctness experiments effortless |

## Side-by-Side: Ownership & Visibility

Both compilers catch use-after-move bugs at compile time, but they place the visual signal in different spots:

- **Blood:** Requires explicit `move` (and `mut`) **at the call site**. You can tell whether a function consumes a value without jumping to its definition. Reusing a moved binding produces `use_after_move`.
- **Rust:** Determines move vs. borrow from the **callee's signature** (`Vec<T>` vs. `&Vec<T>`). Reusing a moved binding produces `E0382`.

### Runnable Comparison (Blood 0.0.25 vs. Rust 1.92)

**Blood (`main.blood`):**

```blood
namespace hello

fn size(jobs: Vec<str>) -> u64 {
    jobs.len()
}

fn enqueue(mut jobs: Vec<str>) {
    jobs.push("Finch")
}

fn finish(move jobs: Vec<str>) -> u64 {
    size(jobs)
}

test "read, edit, hand off" {
    let jobs: Vec<str> = Vec.new()
    assert size(jobs) == 0
    enqueue(mut jobs)
    assert size(jobs) == 1
    assert finish(move jobs) == 1
    // Adding `assert size(jobs) == 1` here triggers `use_after_move`
}
```

**Rust (`ownership.rs`):**

```rust
fn size(jobs: &[String]) -> usize {
    jobs.len()
}

fn enqueue(jobs: &mut Vec<String>) {
    jobs.push(String::from("Finch"));
}

fn finish(jobs: Vec<String>) -> usize {
    size(&jobs)
}

#[test]
fn read_edit_hand_off() {
    let mut jobs = Vec::new();
    assert_eq!(size(&jobs), 0);
    enqueue(&mut jobs);
    assert_eq!(size(&jobs), 1);
    assert_eq!(finish(jobs), 1);
    // Adding `assert_eq!(size(&jobs), 1);` here triggers `E0382`
}
```

Run both side by side:

```bash
(cd hello && blood check && blood test)
rustc --test ownership.rs -o queue-tests && ./queue-tests
```

## Feature & Ecosystem Matrix

| Aspect | Blood (0.0.25) | Rust (Stable) |
| :--- | :--- | :--- |
| Lifetime annotations (`'a`) | None (origin-inferred `view T` + `from { ... }`) | Explicit lifetime parameters when elision does not apply |
| Call-site mutation / move | Explicit `mut x` / `move x` required | `&mut x` explicit; moves look identical to copies |
| Side-effect tracking | Built into types (`needs { ... }`, `provide { ... }`) | Manual trait objects / generics / dependency injection |
| Built-in property & model testing | `std.Tape` shrinking + `pkg/verify` + `@budget` | External crates (`proptest`, `quickcheck`, `loom`) |
| Stability & security posture | Pre-alpha; breaking changes expected; unaudited crypto/TLS | Strict stability promise; audited production ecosystem |

## Pre-1.0 Compatibility & Safety Realism

Do not treat pre-alpha Blood as equivalent to Rust's safety or stability guarantees today:

1. **Ownership checker gaps:** Blood's maintainers explicitly document pre-alpha cases the checker can still miss.
2. **Unaudited cryptography and TLS:** Never use Blood's built-in crypto or TLS packages (`std.crypto`, `pkg/tls`, `pkg/http/tls`, `pkg/jwt`) to protect sensitive production traffic.
3. **Silent behavior changes across pre-alpha releases:** For example, when matching a struct field that shared its name with a constant (`PORT = 8080`), shorthand `Server.Tcp { PORT }` accepted only `8080` in `0.0.25` but bound a fresh variable (unexpectedly accepting `3000`) in `0.0.26`:

| Input Port | `Server.Tcp { PORT }` in 0.0.25 | `Server.Tcp { PORT }` in 0.0.26 | `Server.Tcp { PORT: PORT }` (Both) |
| :--- | :--- | :--- | :--- |
| `8080` | Accepted | Accepted | Accepted |
| `3000` | Rejected | Accepted (unexpected) | Rejected |

Keep your compiler version pinned in `package.blood` and always include negative tests (inputs that *must* be rejected) before upgrading a pre-1.0 compiler.
