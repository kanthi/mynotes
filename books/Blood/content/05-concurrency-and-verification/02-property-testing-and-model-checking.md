# Property Testing, Model Checking & `@budget`

Most systems languages ship only basic unit tests and leave fuzzing, property shrinking, state-machine model checking, and allocation regression checks to fragmented third-party crates. Blood builds all three directly into `blood test`, `pkg/verify`, and `blood profile`.

![Built-In Verification: Shrinking, Model Checking & Budgets](../../images/diagram-verification-loop.svg)

## 1. Seeded Property Testing with Automatic Shrinking (`std.Tape`)

Add `(seed: u64, mut random: std.Tape)` to any `test` block to turn it into a property-based test. Blood sweeps multiple seeds (`0..7` by default, or `--seeds 0:500` / `--fuzz 30s`) and, on any failure, automatically **shrinks** the random tape to the smallest failing input.

### Tutorial A: Catching a Pagination Rounding Bug

This example from the official README has a classic integer-division bug (`rows / 25` rounds down whenever the last page is partially full):

```blood
fn page_count(rows: u64) -> u64 {
    rows / 25
}

test "all rows fit on the pages" (seed: u64, mut random: std.Tape) {
    let rows = random.pick(1000)
    assert page_count(rows) * 25 >= rows
}
```

Run `blood test`. With `seed 0`, Blood discovers a failure (for example, `535` rows), shrinks it all the way down to **`1` row**, and prints a deterministic replay token (`--replay bt1_...`). Running the printed `--replay` command reproduces the exact failure:

```text
assertion_failed: 0 < 1
```

You can also pass `--trace <TOKEN>` to inspect the exact VM frames and the last 256 execution events leading to the assertion failure. Fixing `page_count` to `(rows + 24) / 25` makes the property pass across all seeds!

### Tutorial B: Shrinking Stateful Sequences (The Bank Vault)

Property tests shine on stateful systems. Adapted from the [blood-lang.org](https://blood-lang.org/) homepage demo, this `Vault` forgets to check `v.locked` inside `.Withdraw`:

```blood
struct Vault {
    balance: u64,
    locked: bool,
}

enum Action {
    Deposit(u8),
    Withdraw(u8),
    Lock,
}

fn apply(mut v: Vault, action: Action) {
    match action {
        .Deposit(n) => {
            if !v.locked {
                v.balance += n.to_u64()
            }
        }
        .Withdraw(n) => {
            // Bug: missing `if !v.locked` guard!
            let n = n.to_u64()
            if v.balance >= n {
                v.balance -= n
            }
        }
        .Lock => {
            v.locked = true
        }
    }
}

test "a locked balance never decreases" (seed: u64, mut random: std.Tape) {
    let v = Vault { balance: 0, locked: false }
    for _ in 0..random.pick(10) {
        let before = v
        apply(mut v, random.draw<Action>())
        if !before.locked {
            continue
        }
        assert v.balance >= before.balance
    }
}
```

Even if the initial random sequence that broke the invariant had 8 noisy operations (`Deposit(71)`, `Withdraw(197)`, `Deposit(33)`, `Lock`, ...), Blood's shrinker reduces it to the minimal 3-step counterexample: **`Deposit(1)` -> `Lock` -> `Withdraw(1)`**!

## 2. Finite-State Model Checking (`pkg/verify`)

Random testing can miss rare interleavings. Blood's first-party `verify` package (`blood pkg add verify`) exhaustively explores **every reachable state** of a finite model (`Model<S, A>` with `init`, `actions`, `step`, `check`) using breadth-first search—and if an invariant breaks, returns the **shortest path** to the violation.

### Tutorial C: Proving an Airlock Interlock

On [blood-lang.org](https://blood-lang.org/), the Airlock demo models two doors (`inner` and `outer`) that must **never both be open at the same time**. When `interlock: false`, both doors check the lock before either opens, and the model checker finds a **4-step counterexample** where both doors are open simultaneously. With `interlock: true`, `try_explore` proves the invariant holds across all reachable states:

```blood
test "both doors must never be open together" {
    let lock = Airlock { interlock: true }
    let model = verify.spec<Airlock, State, Action>(lock)
    let report = model.try_explore(.{ name: "airlock" })
    assert report.verdict is verify.Proof.Proved { .. }
}
```

`pkg/verify` supports four verification modes:

- **`explore` / `liveness`:** Exhaustive finite-state invariant and liveness checking returning a typed `verify.Proof` (`.Proved`, `.Bounded`, `.Sampled`, `.Violated`, `.Unknown`).
- **`verify.property(seed: ..., trials: ...)`:** Closure-based property runner for quick algebraic checks (e.g., round-trip `zigzag_decode(zigzag_encode(bits)) == bits`).
- **`conform` (`Sut<S, A>`):** Tests a real implementation against its reference model.
- **`linearizable` & `verify.breaks(...).assert_caught()`:** Linearizability checking for concurrent data structures and built-in mutation testing to prove your assertions catch injected bugs.

## 3. Enforcing Zero-Allocation Hot Paths (`@budget` & `blood profile`)

Functional tests alone cannot catch a subtle performance regression—for example, someone fixing an ownership error by slipping `.clone()` into a hot parser loop. Blood solves this with mechanical performance gates:

- **`@budget(max_heap_allocs: 0, max_buffer_copies: 0)`:** Attach this attribute to a private test wrapper around a hot path. If any edit introduces even a single heap allocation or buffer copy, `blood test` traps immediately at the offending line (`heap_budget_exceeded` / `buffer_copy_budget_exceeded`).
- **`blood profile`:** Measure hardware instruction counts, allocations, and buffer copies against a saved baseline:

```bash
blood profile my_entry --save baseline
# ... edit code ...
blood profile my_entry --compare baseline   # exits with code 2 on regression!
blood profile my_entry --fn parse --asm --static
```

## Next Steps

Explore how Blood eliminates boilerplate for JSON, CLI parsers, SoA layouts, SQL, and HTTP in [Part 6: Metaprogramming & Batteries-Included Stack](../06-metaprogramming-and-batteries/01-compile-time-derive.md).
