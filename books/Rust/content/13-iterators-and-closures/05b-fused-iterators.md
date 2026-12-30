---
title: FusedIterator — Why Fuse Matters
---

# FusedIterator — Why Fuse Matters

## Thesis

**`FusedIterator`** marks iterators that keep returning `None` forever after the first `None`. Adapters like `fuse()` wrap a flaky iterator so callers (and `Iterator` combinators) can assume fusion.

## Mental model

```text
  Ordinary iterator:  Some, Some, None, Some?  ← "zombie" possible
  Fused:              Some, Some, None, None, None, …
```

`Iterator::fuse` returns `Fuse<Self>` implementing `FusedIterator`.

## Worked example

```rust
// fused_demo.rs
use std::iter::{Fuse, FusedIterator};

struct OnceThenWeird {
    state: u8,
}
impl Iterator for OnceThenWeird {
    type Item = i32;
    fn next(&mut self) -> Option<i32> {
        self.state = self.state.saturating_add(1);
        match self.state {
            1 => Some(10),
            2 => None,
            3 => Some(99), // zombie value — bad manners
            _ => None,
        }
    }
}

fn main() {
    let mut raw = OnceThenWeird { state: 0 };
    println!("raw: {:?} {:?} {:?} {:?}", raw.next(), raw.next(), raw.next(), raw.next());

    let mut fused: Fuse<_> = (OnceThenWeird { state: 0 }).fuse();
    println!(
        "fused: {:?} {:?} {:?} {:?}",
        fused.next(),
        fused.next(),
        fused.next(),
        fused.next()
    );
    fn assert_fused<I: FusedIterator>(_: &I) {}
    assert_fused(&fused);
}
```

```text
raw: Some(10) None Some(99) None
fused: Some(10) None None None
```

## Where the adapter takes effect

The raw iterator reaches state 3 on its third call. The fused iterator has already observed `None` at state 2, so the caller never sees 99. A normal `for` loop ends at the first `None` in either case. Direct calls to `next` expose the difference.

There is a timing subtlety. An adapter cannot observe an earlier call made before you wrapped the iterator. Insert this inside `main` and predict the first value after wrapping.

```rust
let mut late = OnceThenWeird { state: 0 };
assert_eq!(late.next(), Some(10));
assert_eq!(late.next(), None);
let mut wrapped = late.fuse();
assert_eq!(wrapped.next(), Some(99));
assert_eq!(wrapped.next(), None);
assert_eq!(wrapped.next(), None);
```

## When to use the marker trait

Wrap the iterator before the first poll if your consumer requires permanent exhaustion. Implement `FusedIterator` only when the iterator already guarantees that behavior. A library can rely on the marker and skip extra checks. The saturating increment in this example keeps repeated calls from overflowing the demonstration counter.

## Sources

- [`std::iter::FusedIterator`](https://doc.rust-lang.org/std/iter/trait.FusedIterator.html)
- [`Iterator::fuse`](https://doc.rust-lang.org/std/iter/trait.Iterator.html#method.fuse)
