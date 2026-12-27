# Memory Layout & Zero-Copy Patterns

Predictable memory layout is the foundation of systems performance. Blood gives you **zero garbage collection, zero hidden reference counting**, inline small-string optimization, and compile-time Structure-of-Arrays (`std.SoA`) transformations so you can reason about every cache line and heap allocation.

![Blood Zero-RC Memory Layout & Structure-of-Arrays](../../images/diagram-memory-layout.svg)

## Exact Layouts of Core Types

| Type | Stack Size (64-bit) | Representation & Allocation Behavior |
| :--- | :--- | :--- |
| `str` (<= 23 bytes) | 24 bytes | **Inline SSO:** 23 payload bytes + length tag; **zero heap allocation**, zero free cost |
| `str` (> 23 bytes) | 24 bytes | `{ ptr, len, cap }`; static literals (`cap == 0`) and `view str` are never freed in place |
| `buf<T>` / `Vec<T>` | 24 bytes | `{ ptr, len, cap }` header pointing to contiguous heap storage (48-bit capacity check in v0.0.24) |
| `Box<T>` | 8 bytes (separate alloc) | Uniquely owned heap allocation (separate `std.Box` allocation hardened in v0.0.24) |
| Recursive `enum` | Tag + payload | Headerless, uniquely owned cells; deep-copied only on explicit `.clone()` |

## Zero-Copy Slicing & `std.text.into_bytes`

When parsing logs, HTTP headers, or CSV records, avoid allocating temporary owned strings inside inner loops:

1. **Annotate borrowed slices explicitly:** `let slice: view str = line[start..end]` borrows zero-copy. Leaving off `: view str` when binding into an owned `str` copies the bytes!
2. **Use `get_view` instead of `get`:** `v.get_view(i)`, `m.get_view(k)`, and `m.get_view_str(key)` borrow without cloning; `Vec.get(i)` and `Map.get(k)` clone on a hit.
3. **Consume strings into bytes without copying (v0.0.24+):** Use `std.text.into_bytes` for zero-copy native conversion when handing text buffers to byte-oriented parsers or encoders.
4. **Read-only cuts stay read-only (v0.0.24+):** Writing through a returned read-only slice is refused at compile time; request a mutable view explicitly with `.view_of_mut()` when in-place mutation is intended.

```blood
fn first_token(line: str) -> view str {
    let idx = 0u64
    let bytes = line.as_bytes()
    while idx < bytes.len() && bytes[idx] != b' ' {
        idx += 1u64
    }
    line[0..idx]
}

test "zero-copy token slicing" {
    let line = "ERROR timeout connecting to replica"
    let level: view str = first_token(line)
    assert level == "ERROR"
}
```

## Cache-Friendly Columnar Storage (`@derive(std.SoA)`)

When iterating over thousands of entities where a hot pass reads only one or two fields (such as physics positions, timestamps, or status flags), an Array-of-Structs (`Vec<Particle>`) pulls unused fields into L1/L2 cache lines.

Annotating a `Copy` struct with `@derive(Copy, std.SoA)` generates a Structure-of-Arrays container storing each field in its own contiguous column:

```blood
@derive(Copy, std.SoA)
struct Star {
    x: u8,
    y: u8,
}
```

- **AoS memory:** `[x0, y0, x1, y1, x2, y2, ...]`
- **SoA memory:** `x: [x0, x1, x2, ...]`, `y: [y0, y1, y2, ...]`

LLVM's auto-vectorizer can process dense `x[]` and `y[]` columns with AVX2/NEON SIMD instructions with no scatter/gather overhead.

## Common Ownership & Copy Traps (`blood guide traps`)

| Trap | What Goes Wrong | Idiomatic Fix |
| :--- | :--- | :--- |
| `f(p, g(mut p))` | Evaluation order can pass modified `p` to `f` | Save the field or copy `p` into a local before calling `f` |
| `f(mut g()?)` | Non-place expression passed as `mut` (`invalid_inout_argument`) | Bind `let x = g()?` first, then call `f(mut x)` |
| `move v[i]` | Moving out of an indexed slot fails (`move_from_index`) | Use `std.Vec.replace(mut v, i, move new_val)` or `std.Vec.take(mut v, i)` |
| `rest(opt ?? "")` | Returning a slice of a branch-picked string is rejected | Match explicitly: `match opt { .Some(s) => rest(s), .None => "" }` |
| Hidden `.clone()` in hot loop | Functional tests pass while latency doubles | Guard hot paths with `@budget(max_heap_allocs: 0, max_buffer_copies: 0)` |

## Next Steps

Move to [Part 4: Typed Effects & Mock-Free Testing](../04-effects-and-errors/01-typed-effects-needs-and-fails.md) to compose zero-cost capability layers.
