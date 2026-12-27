# Linear Types, `defer` & Arenas

Rust's type system is **affine**: a value can be used *at most once*, and if you forget to consume it, its `Drop` destructor runs silently at scope exit. Blood goes one step further with **first-class linear types**: a linear value must be consumed *exactly once* on every control-flow path, or compilation fails with `linear_not_consumed`.

## Why Linear Types Matter

Silent drops are convenient for heap buffers, but dangerous for resources whose cleanup can fail, block, or violate protocol invariants:

- **File descriptors (`std.os.Fd`, `DirFd`):** Closing a file can flush buffered writes or report I/O errors; forgetting to close a descriptor leaks OS handles.
- **Structured tasks (`Task<T, E>`):** Silently dropping a task handle without joining or cancelling it risks orphaned background work.
- **Concurrency & storage handles (`Shared<T>`, `Channel<T>`, `kv.KvDb`):** Explicit hand-off guarantees deterministic release and shutdown.

In Blood, generic functions default to `<T>` (implicitly `T: Discard`). Containers and helpers that store linear values opt in with the `?Discard` trait bound (such as `Vec.new_linear<T>()`, `push_linear`, and `drain_with`).

## Pairing Linear Types with `defer` and `errdefer`

Like Zig, Blood provides lexical `defer` and `errdefer` statements that unwind in reverse (LIFO) order on fallthrough, `return`, `?`, `fail`, `break`, and `continue` (note: runtime traps skip defers). Unlike Zig, Blood's linear type checker **proves at compile time** that you did not forget to register cleanup!

```blood
fn write_line(path: str, line: str) -> ()
    needs { std.sys.Fs }
    fails { std.sys.IoError }
{
    let fd: std.os.Fd = std.sys.Fs.open(path, std.sys.OpenHow.Truncate)?
    defer std.sys.Fs.close_quiet(move fd)
    std.sys.Fs.write_all(fd, line)?
}
```

Walk through what the compiler enforces in `write_line`:

1. `std.sys.Fs.open(...)` returns a linear `std.os.Fd`.
2. `defer std.sys.Fs.close_quiet(move fd)` consumes `fd` on every exit path—whether `write_all` succeeds or propagates an `IoError` via `?`.
3. If you delete the `defer` line, compilation fails immediately with `linear_not_consumed`.
4. If you also tried to `move fd` into another function before the `defer` ran, the compiler rejects the double-move.

### Conditional Rollback with `errdefer`

Use `errdefer` when an initialization sequence acquires multiple resources or mutates state and should roll back **only if a subsequent step fails** (returning early via `?` or `fail`), while keeping the resource alive on the success path.

## Scoped Arena Allocation (`provide { std.mem.Arena }`)

For short-lived batch workloads—parsing a request, building a DOM/AST, or running a per-frame layout pass—Blood lets you bind a scoped arena allocator as a capability layer:

```blood
provide { std.mem.Arena } {
    // Scratch allocations inside this block live in the arena
    // and are reclaimed together in O(1) when the block exits.
}
```

Because Blood's origin checker tracks arena regions statically, attempting to return a borrowed slice pointing into an arena that is about to be freed is caught at compile time with `region_escape_return`. To return data out of an arena scope, explicitly promote it to an owned value (`.to_owned()` / `.to_vec()`) or copy it into a caller-owned buffer.

## Next Steps

Move to [Part 4: Typed Effects & Mock-Free Testing](../04-effects-and-errors/01-typed-effects-needs-and-fails.md) to see how `needs`, `fails`, `service`, `layer`, and `provide` turn every external dependency into a compile-time checked, zero-cost swappable contract.
