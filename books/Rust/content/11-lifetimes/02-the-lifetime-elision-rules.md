---
title: The Lifetime Elision Rules
---

# The Lifetime Elision Rules

Every reference in Rust has a lifetime, yet you write explicit `'a` annotations in only a small fraction of functions. That is because `rustc` applies three deterministic **lifetime elision rules** to function and method signatures before running the borrow checker.

## Input vs. Output Lifetimes

- **Input lifetimes** appear in function parameters (`fn foo(x: &str)`).
- **Output lifetimes** appear in the return type (`-> &str`).

## The Three Elision Rules

The compiler applies these rules in exact order:

1. **Rule 1 (Input Assignment):** Every elided lifetime in an input parameter position gets its own distinct lifetime parameter.
   - `fn f(x: &str, y: &str)` becomes `fn f<'a, 'b>(x: &'a str, y: &'b str)`.
2. **Rule 2 (Single Input -> Output):** If there is **exactly one** input lifetime parameter (elided or explicit), that lifetime is assigned to **all** elided output lifetimes.
   - `fn first_word(s: &str) -> &str` becomes `fn first_word<'a>(s: &'a str) -> &'a str`.
3. **Rule 3 (Method `&self` / `&mut self`):** If there are multiple input lifetime parameters, but one of them is `&self` or `&mut self`, the lifetime of `self` is assigned to **all** elided output lifetimes.
   - `fn get_or(&self, fallback: &str) -> &str` becomes `fn get_or<'a, 'b>(&'a self, fallback: &'b str) -> &'a str`.

If any output lifetime remains undetermined after Rule 3, `rustc` refuses to guess and emits a compile error asking for explicit lifetime annotations.

## Walkthrough Examples

```rust
// Rule 1 + Rule 2: 1 input lifetime -> assigned to output automatically
fn trim_prefix(s: &str) -> &str {
    s.strip_prefix("0x").unwrap_or(s)
}

// Rule 1 + Rule 3: method with &self -> output borrows from `self`, NOT `default`
struct Config {
    host: String,
}

impl Config {
    fn host_or<'a>(&'a self, fallback: &'a str) -> &'a str {
        // Explicit `'a` is REQUIRED here because the return value might borrow
        // from `fallback` instead of `self` — Rule 3 alone would be too strict!
        if self.host.is_empty() { fallback } else { &self.host }
    }
}

// Fails elision without `'a`: 2 input lifetimes, no `&self` -> ambiguous output
fn longest<'a>(x: &'a str, y: &'a str) -> &'a str {
    if x.len() >= y.len() { x } else { y }
}

fn main() {
    let cfg = Config { host: String::new() };
    assert_eq!(trim_prefix("0xff"), "ff");
    assert_eq!(cfg.host_or("localhost"), "localhost");
    assert_eq!(longest("rust", "systems"), "systems");
}
```

## Two Common Elision Pitfalls

1. **Hidden elided lifetimes inside structs:** Returning `Parser<'_>` instead of `Parser` makes it visually obvious to callers that the return value still borrows from an input! Enable `#![deny(elided_lifetimes_in_paths)]` in libraries to enforce writing `Parser<'_>`.
2. **Default trait object lifetimes:** A trait object `Box<dyn Trait>` defaults to `Box<dyn Trait + 'static>`, whereas `&'a dyn Trait` defaults to `&'a (dyn Trait + 'a)`. If you need a non-`'static` boxed trait object borrowing from `'a`, write `Box<dyn Trait + 'a>`.
