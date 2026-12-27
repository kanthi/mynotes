# Ownership Without Lifetimes

Blood enforces the same fundamental aliasing invariant as Rust—**one exclusive writer or many shared readers**—at compile time, with no garbage collector and no hidden reference counting. Where Blood diverges sharply is ergonomics: **there are no `'a` lifetime parameters anywhere in the language**. Instead, the compiler tracks where every borrowed view came from (*origin inference*) and requires explicit access modes at call sites.

![Ownership Without Lifetime Annotations](../../images/diagram-ownership-lanes.svg)

> [!WARNING]
> **Pre-Alpha Checker Notice:** Per `.github/SECURITY.md`, Blood's ownership checker is still hardening (v0.0.24 closed several soundness gaps around borrowed handles, read-only cuts, and callbacks, and v0.0.25 fixed loop-body `view_escapes` false positives and cold-check performance) and still has known pre-alpha gaps. Treat it as an evolving safety boundary until 1.0.

## Call-Site Access Modes: Borrow, `mut`, and `move`

Function parameters default to **read-only borrows**. If a callee mutates an argument or takes ownership of it, both the function signature and the call site must state it explicitly:

| Parameter Mode | Call-Site Syntax | Semantics |
| :--- | :--- | :--- |
| `x: T` (default) | `f(x)` | Read-only borrow; many readers allowed simultaneously |
| `mut x: T` | `f(mut x)` | Exclusive mutable borrow; repeated at call site (dot-method receivers infer `mut` automatically) |
| `move x: T` | `f(move x)` | Transfers ownership; touching `x` again before reassignment fails with `use_after_move` |

```blood
// x is a read-only borrow; acc is an exclusive mutable borrow; label is moved in
fn record_metric(x: str, mut acc: Vec<str>, move label: str) -> u64 {
    acc.push(move label)
    acc.len() + x.len()
}

test "explicit call-site mut and move" {
    let items: Vec<str> = []
    let tag: str = "latency_ms"

    // Call site makes mutation and ownership transfer immediately visible
    let total = record_metric("api", mut items, move tag)
    assert total == 4
    assert items.len() == 1
    assert items[0] == "latency_ms"
}
```

> [!NOTE]
> **Place-Only `mut` Arguments (v0.0.23+):** Passing non-place expressions such as `f(mut g()?)`, `if`/`match` blocks, or `str` slices as `mut` arguments is rejected with `invalid_inout_argument`. Bind the value to a variable first (`let x = g()?` then `f(mut x)`).

## Origin-Inferred Views (`view T` and `from { a, b }`)

A view (`view str`, `[T]`, or `view T`) borrows storage without owning it. The compiler tracks every view's **origins** (which locals or parameters it could borrow from) and enforces strict refusal rules:

- **Non-lexical last use (`live_view`):** A view blocks mutation of its underlying place only until the view's last use. Sibling struct fields remain independently writable while another field is viewed.
- **No escaping locals (`view_escapes`):** Returning a view of a local variable or a slice allocated inside an arena (`region_escape_return`) is rejected at compile time.
- **Optional origin ceilings (`from { a, b }`):** When returning a view from a function with multiple borrowed inputs, Blood infers the origin union automatically—or lets you narrow it with `from { a, b }` without introducing lifetime variables into generic parameter lists.
- **Second-class closures (`second_class_closure`):** Capturing closures can only be passed inline to higher-order functions (such as `xs.filter { x => x.ok }`). Returning or storing a capturing closure in a struct is rejected, which eliminates an entire class of `'static + FnMut` lifetime puzzles.

## Zero-RC Memory Layout & the Clone Ladder

Because Blood never inserts hidden `Arc`/`Rc` clones or garbage-collection barriers, copies are always explicit via `.clone()`. To keep hot loops allocation-free, Blood's standard library documents a strict **Clone Ladder** (see `blood guide traps`):

1. **Borrow first (zero copy):** Use `v[i]`, `v.get_view(i)`, `m.get_view(k)`, `m.get_view_str(key)`, or `v.view_of()[a..b]`.
2. **Move into a sink (zero copy):** Use `v.push(move x)`, `Vec.append_move(mut v, move more)`, or extract from an indexed slot with `std.Vec.replace(mut v, i, move x)` / `std.Vec.take(mut v, i)`. (Moving directly out of `v[i]` is rejected with `move_from_index`.)
3. **Own only when required:** Call `.to_owned()` or `.to_vec()` to promote a view to an owned value, or `.clone()` to duplicate an owner.

> [!CAUTION]
> **Two Common Accidental-Clone Traps:**
> 1. `Vec.get(i)` and `Map.get(k)` **clone** the element on a hit. Use `v.get_view(i)` and `m.get_view(k)` when you only need to inspect the value!
> 2. Assigning a string slice `s[a..b]` into an owned `str` copies the bytes. Annotate `let tail: view str = s[a..b]` to guarantee a zero-copy borrow.

```blood
test "zero-copy view slicing vs owned clone" {
    let message: str = "blood-systems-language"
    let prefix: view str = message[0..5]
    assert prefix == "blood"

    // Promote to an owned str only when the value must outlive `message`
    let owned_copy: str = prefix.to_owned()
    assert owned_copy == "blood"
}
```

## Next Steps

See how Blood prevents leaked file descriptors, tasks, and channels at compile time in [Linear Types, `defer` & Arenas](02-linear-types-defer-and-arenas.md).
