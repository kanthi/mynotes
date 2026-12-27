# Traits, Generics & Core Collections

Blood combines static dispatch, concise generics, and zero-RC standard collections (`Vec<T>`, `Map<K, V>`, `Option<T>`, `Result<T, E>`) with an explicit prelude so common containers require zero boilerplate.

## The `@prelude` Types

Only a small, curated set of core types and traits resolve bare without a dot prefix:

- **Collections:** `Vec<T>`, `Map<K, V>`
- **Sum types:** `Option<T>` (`.Some(v)`, `.None`), `Result<T, E>` (`.Ok(v)`, `.Err(e)`)
- **Comparison & errors:** `Ordering`, `Eq`, `NotFound`

Everything else—such as `std.Show`, `std.Ord`, `std.Shareable`, `std.num.clamp`, or `std.text`—uses explicit dot paths.

## Core Traits & Bounds

Blood uses traits with static dispatch (no hidden vtables by default) to express type capabilities:

| Trait / Bound | Meaning |
| :--- | :--- |
| `Copy` | Value can be bitwise-copied implicitly (scalars, small POD structs via `@derive(Copy)`) |
| `Eq` / `std.Ord` | Value equality and total ordering (derivable or custom `impl`) |
| `std.Show` | Human-readable formatting for diagnostics and assertions |
| `Discard` (default) | Value may be dropped at scope exit; every unconstrained `<T>` implies `T: Discard` |
| `?Discard` | Opts a generic parameter into accepting **linear** types (`std.os.Fd`, `Task<T, E>`, `Channel<T>`) |
| `std.Shareable` | Safe to share across concurrent tasks (required by `std.sync.SingleFlight` keys) |

> [!NOTE]
> **Encapsulation & Trait Hygiene (v0.0.20–v0.0.24):** Private trait implementations cannot silently intercept method calls across packages or `std`, and primitive/reserved names (`Self`, `r#Self`, root primitives) cannot be shadowed on `struct`, `enum`, `trait`, `service`, or `type` declarations.

## Working with `Vec<T>` and `Map<K, V>`

`Vec<T>` and `Map<K, V>` are backed by zero-RC 24-byte buffers. Remember the golden rule of Blood's Clone Ladder: **`get_view` borrows; `get` clones**.

```blood
fn count_matches(items: Vec<str>, needle: str) -> u64 {
    let hits = 0u64
    for i in 0..items.len() {
        if items[i] == needle {
            hits += 1u64
        }
    }
    hits
}

test "Vec indexing, pushing with move, and zero-copy views" {
    let words: Vec<str> = []
    words.push("blood")
    words.push("fast")
    words.push("blood")

    assert words.len() == 3
    assert count_matches(words, "blood") == 2

    // Replace an indexed slot without triggering move_from_index
    let old = std.Vec.replace(mut words, 1, "safe")
    assert old == "fast"
    assert words[1] == "safe"
}
```

### Storing Linear Values in `Vec`

Because ordinary `Vec<T>` assumes `T: Discard`, storing linear handles (like open file descriptors or `Task` handles) uses the linear `Vec` constructors and explicit draining:

- `Vec.new_linear<T>()` creates a vector accepting `T: ?Discard`.
- `push_linear` moves a linear value into the vector.
- `drain_with` consumes every element with a cleanup closure so no linear handle can ever be silently dropped.

## Inline Higher-Order Closures

Blood closures are **second-class inline values** passed directly to higher-order combinators (such as `xs.filter { x => x > 0 }`). Because closures cannot escape into heap structs or return values, they never require `'static` or `Box<dyn Fn>` lifetime gymnastics—and they inline cleanly under LLVM `-O3`.

```blood
test "second-class closures with Option and ranges" {
    let nums: Vec<u64> = [2, 5, 8, 11, 14]
    let sum_even = 0u64
    for i in 0..nums.len() {
        if nums[i] % 2 == 0 {
            sum_even += nums[i]
        }
    }
    assert sum_even == 24
}
```

## Next Steps

Move to [Part 3: Ownership, Views & Linear Types](../03-ownership-and-memory/01-ownership-without-lifetimes.md) to learn how Blood's origin checker guarantees memory safety without `'a` lifetime annotations.
