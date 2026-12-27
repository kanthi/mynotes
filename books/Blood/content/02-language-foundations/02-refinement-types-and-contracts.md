# Refinement Types & Contracts

In most systems languages, domain invariants like "a calendar month is between 1 and 12" or "a port number is non-zero" live only in comments or defensive `if` checks scattered across callers. Blood builds **refinement types** directly into the type system with `where` predicates and `.check` runtime validation.

![Refinement Types: Compile-Time Proofs & Runtime .check](../../images/diagram-refinement-types.svg)

## Declaring a Refinement Type with `where`

Attach a boolean predicate referencing `self` directly to a type alias:

```blood
type Month = u8 where self >= 1 && self <= 12

fn quarter(m: Month) -> str {
    match m {
        1 | 2 | 3 => "Q1"
        4 | 5 | 6 => "Q2"
        7 | 8 | 9 => "Q3"
        10 | 11 | 12 => "Q4"
    }
}

test "refined month eliminates fallback match arms" {
    assert quarter(1) == "Q1"
    assert quarter(6) == "Q2"
    assert quarter(9) == "Q3"
    assert quarter(12) == "Q4"
}
```

Look closely at two things happening in `quarter`:

1. **Compile-time literal rejection:** Passing `quarter(0)` or `quarter(13)` is a **compile error**—the compiler evaluates the `where` predicate against known literals and refuses out-of-range values before a binary is ever produced.
2. **Exhaustive `match` without `_ =>`:** Because `m` has type `Month` (`1..=12`), the compiler knows `0` and `13..=255` are impossible. You do not need a dead-code fallback arm like `_ => unreachable!()`.

## Validating Runtime Input with `.check`

When a value arrives at runtime—from user input, a JSON payload, a CLI flag, or a network packet—the compiler cannot prove statically that it satisfies the predicate. Instead, you validate it once at the boundary using `.check`:

```blood
type Month = u8 where self >= 1 && self <= 12
type Percentage = u8 where self <= 100

fn quarter_from_raw(raw: u8) -> str {
    let m = Month.check(raw) ?? 1
    match m {
        1 | 2 | 3 => "Q1"
        4 | 5 | 6 => "Q2"
        7 | 8 | 9 => "Q3"
        10 | 11 | 12 => "Q4"
    }
}

fn apply_discount(price_cents: u64, pct: Percentage) -> u64 {
    price_cents * (100u64 - pct.to_u64()) / 100u64
}

test "runtime .check at boundaries" {
    assert quarter_from_raw(4) == "Q2"
    assert quarter_from_raw(99) == "Q1"

    let valid_pct = Percentage.check(25) ?? 0
    assert apply_discount(1000, valid_pct) == 750

    // Invalid literal: Percentage.check(150) fails at runtime and falls back to 0
    let invalid_pct = Percentage.check(150) ?? 0
    assert apply_discount(1000, invalid_pct) == 1000
}
```

### Why Parse-Don't-Validate Matters in Blood

Validating via `Type.check(raw)` at the system edge gives every downstream function a statically checked contract:

- **No redundant defensive checks:** Internal functions accept `Month` or `Percentage` directly instead of re-checking bounds in every helper.
- **Self-documenting APIs:** Callers immediately see the legal domain of a parameter in `blood map --sig` output without reading implementation code.
- **Safer refactoring:** If you tighten a `where` predicate (for example, changing a port type to require `self >= 1024`), every invalid literal call site fails compilation immediately.

## Next Steps

Continue to [Part 3: Ownership, Views & Linear Types](../03-ownership-and-memory/01-ownership-without-lifetimes.md) to see how Blood achieves zero-GC memory safety without `'a` lifetime annotations.
