# Values, Types & Control Flow

Blood's syntax is intentionally explicit and self-contained. Any function you read in isolation tells you where every symbol comes from, which arguments can be mutated or consumed, what external services it touches, and how it can fail.

## Zero Import Statements: Explicit Dot Paths

Blood has **no file-level `import` or `use` headers**. Only a small `@prelude` set (`Vec`, `Option`, `Result`, `Map`, `Ordering`, `NotFound`, `Eq`) resolves bare. Everything else is referenced with its explicit dot path, such as `std.sys.Fs.read_text` or `std.num.clamp`.

This design eliminates import-churn merge conflicts and lets both human reviewers and coding agents understand any snippet without scrolling to the top of a file.

## Variables, Primitives & String Interpolation

In Blood, `let` bindings are **mutable by default**—there is no `let mut` keyword. Mutability restrictions apply at function boundaries (parameters are read-only borrows by default unless annotated `mut`).

Numeric literals support explicit type suffixes (`0u64`, `1u8`, `180u64`), strings support `"${expr}"` interpolation, and byte literals use `b"..."`:

```blood
fn clamp_tempo(bpm: u64) -> u64 {
    std.num.clamp<u64>(bpm, 60u64, 180u64)
}

test "bindings, arithmetic, and string interpolation" {
    let tempo = 210u64
    tempo = clamp_tempo(tempo)
    assert tempo == 180u64

    let label = "BPM: ${tempo}"
    assert label == "BPM: 180"
}
```

### Memory Layout of `str` and `Vec<T>`

Blood avoids hidden heap allocations for small strings:

- `str` is **24 bytes** with inline small-string optimization (SSO) for strings up to **23 bytes** (zero heap allocation).
- `buf<T>` (backing `Vec<T>` and `Box<T>`) is a zero-RC **24-byte** header `{ ptr, len, cap }`.
- Static text (`cap == 0`) and borrowed `view str` slices are never freed in place.

## Structs, Default Fields & Encapsulation

Structs group named fields and support default field values. Visibility is controlled with `pub` and `priv`—starting in v0.0.22, external packages attempting to read another package's `priv` struct fields are rejected at compile time with `sealed_field_read`.

```blood
struct Vault {
    balance: u64,
    locked: bool = false,
}

fn deposit(mut v: Vault, amount: u64) {
    if !v.locked {
        v.balance += amount
    }
}

test "struct initialization and field defaults" {
    let v = Vault { balance: 100 }
    assert !v.locked

    deposit(mut v, 50)
    assert v.balance == 150

    v.locked = true
    deposit(mut v, 25)
    assert v.balance == 150
}
```

Notice that `deposit(mut v, 50)` repeats `mut` at the call site. We explore why in [Ownership Without Lifetimes](../03-ownership-and-memory/01-ownership-without-lifetimes.md).

## Enums, Leading-Dot Variants & Exhaustive `match`

Enums can carry typed payloads, and Blood supports concise **leading-dot variant syntax** (`.Some(x)`, `.None`, `.Deposit(n)`) whenever the enum type is known from context.

The `is` operator tests whether a value matches a pattern directly inside `assert` or `if` expressions:

```blood
enum Action {
    Deposit(u64),
    Withdraw(u64),
    Lock,
}

struct Account {
    balance: u64,
    locked: bool,
}

fn apply(mut acc: Account, action: Action) {
    match action {
        .Deposit(n) => {
            if !acc.locked {
                acc.balance += n
            }
        }
        .Withdraw(n) => {
            if !acc.locked && acc.balance >= n {
                acc.balance -= n
            }
        }
        .Lock => {
            acc.locked = true
        }
    }
}

test "enum matching and pattern checks" {
    let acc = Account { balance: 0, locked: false }
    apply(mut acc, .Deposit(100))
    apply(mut acc, .Withdraw(40))
    apply(mut acc, .Lock)
    apply(mut acc, .Withdraw(10))

    assert acc.balance == 60
    assert acc.locked

    let maybe_name: Option<str> = .Some("Ada")
    assert maybe_name is .Some
}
```

## Loops, Ranges & Fallback Operators (`??` and `?`)

Blood supports `for i in start..end` ranges, `while` loops, and two concise operators for handling absence and failure:

- `expr ?? fallback` unwraps an `Option` or fallible expression, substituting `fallback` if it is `.None` or fails.
- `expr?` propagates a failure to the enclosing function's `fails { ... }` clause.

```blood
fn parse_or_default(raw: str, fallback: u64) -> u64 {
    std.num.parse_u64(raw.trim()) ?? fallback
}

fn sum_range(limit: u64) -> u64 {
    let total = 0u64
    for i in 0..limit {
        total += i
    }
    total
}

test "fallback operator and range loops" {
    assert parse_or_default("  42\n", 10) == 42
    assert parse_or_default("invalid", 10) == 10
    assert sum_range(5) == 10
}
```

> [!TIP]
> **Slice Borrowing Trap with `??`:** Do not slice the result of `o ?? ""` in a return expression (e.g., `rest(o ?? "")`). Instead, match the branches explicitly: `match o { .Some(s) => rest(s), .None => "" }`.

## Next Steps

See how Blood narrows primitive and domain types at compile time in [Refinement Types & Contracts](02-refinement-types-and-contracts.md).
