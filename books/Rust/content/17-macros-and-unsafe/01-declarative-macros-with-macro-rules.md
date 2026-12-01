---
title: Declarative Macros with macro_rules!
---

# Declarative Macros with `macro_rules!`

Declarative macros (`macro_rules!`) perform **pattern-based syntax expansion** directly on Rust token trees before type checking. Unlike C preprocessor `#define` macros—which perform blind text substitution and suffer from operator-precedence bugs and variable capture—Rust declarative macros are **hygienic** for local variables and parse structured syntactic fragments.

## Fragment Specifiers and Repetition

A `macro_rules!` definition consists of match arms mapping a **matcher** pattern to a **transcriber** template:

| Specifier | Matches | Example |
|-----------|---------|---------|
| `expr` | Any Rust expression | `1 + 2`, `foo.bar()` |
| `ident` | An identifier or keyword | `my_var`, `Point` |
| `ty` | A type | `Vec<String>`, `&'a str` |
| `path` | A qualified path | `std::collections::HashMap` |
| `pat` | A pattern | `Some(x)`, `1..=5` |
| `stmt` | A statement | `let x = 1;` |
| `block` | A `{ ... }` block expression | `{ a(); b() }` |
| `item` | A top-level item (`fn`, `struct`, `impl`, ...) | `struct Foo;` |
| `meta` | Attribute contents | `derive(Debug)` |
| `vis` | Visibility qualifier | `pub`, `pub(crate)`, or empty |
| `tt` | A single **token tree** (one token or matched `(...)`/`[...]`/`{...}`) | Anything! |

> [!NOTE]
> **Rust 2024 Edition update:** In Rust 2024, `$x:expr` also matches `const { ... }` blocks and `_` expressions. If you need the legacy 2021 expression grammar, use `expr_2021`.

### Repetition Syntax

- `$( ... )*` — zero or more repetitions.
- `$( ... )+` — one or more repetitions.
- `$( ... )?` — zero or one (optional).
- Optional separator token before `*`/`+`: `$( $k:expr => $v:expr ),* $(,)?` accepts an optional trailing comma cleanly.

## Complete Runnable Example: `hashmap!` and Counting Elements

```rust
use std::collections::HashMap;

macro_rules! count_exprs {
    () => { 0usize };
    ($head:expr $(, $tail:expr)*) => { 1usize + count_exprs!($($tail),*) };
}

macro_rules! hashmap {
    // Empty map
    () => {
        HashMap::new()
    };
    // Key => Value pairs with optional trailing comma and pre-allocated capacity
    ( $( $key:expr => $val:expr ),+ $(,)? ) => {{
        let cap = count_exprs!($($key),+);
        let mut map = HashMap::with_capacity(cap);
        $(
            map.insert($key, $val);
        )+
        map
    }};
}

fn main() {
    let ports = hashmap! {
        "http" => 80,
        "https" => 443,
        "postgres" => 5432,
    };
    assert_eq!(ports.get("https"), Some(&443));
    assert_eq!(ports.len(), 3);
}
```

Notice the double braces `{{ ... }}` in the transcriber: the outer braces delimit the macro arm, and the inner braces form a single block expression so `hashmap!{ ... }` can be used anywhere an expression is expected.

## Hygiene and `$crate`

Local bindings introduced inside a `macro_rules!` expansion (`let mut map = ...`) live in the macro's own **syntax context**, so they cannot accidentally shadow or collide with a caller's variable named `map`.

However, **paths to types and traits** are resolved at the call site unless anchored with `$crate::` or `::core::`:

```rust
#[macro_export]
macro_rules! log_value {
    ($val:expr) => {{
        // Use `$crate` for items from your own crate, and `::std` / `::core`
        // for standard library items so callers don't need extra `use` imports.
        let v = $val;
        ::std::eprintln!("[{}:{}] {} = {:?}", ::core::file!(), ::core::line!(), ::core::stringify!($val), v);
        v
    }};
}
```

## Advanced Pattern: Internal Rules and TT Munchers

When parsing custom DSLs, use `@internal` helper arms so users cannot accidentally invoke internal recursion steps, and remember that recursion depth is bounded (`#![recursion_limit = "256"]` if needed):

```rust
macro_rules! sum_all {
    (@acc $acc:expr,) => { $acc };
    (@acc $acc:expr, $head:expr $(, $tail:expr)*) => {
        sum_all!(@acc $acc + $head, $($tail),*)
    };
    ($($items:expr),* $(,)?) => {
        sum_all!(@acc 0, $($items),*)
    };
}

fn main() {
    assert_eq!(sum_all!(10, 20, 30, 40), 100);
}
```

## Debugging Macro Expansion

Install `cargo-expand` (`cargo install cargo-expand`) to inspect the exact Rust code produced after macro expansion:

```bash
cargo expand main
```
