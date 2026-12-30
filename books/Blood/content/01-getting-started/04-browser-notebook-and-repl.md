# Browser Notebooks, WebAssembly REPL & Interactive Learning

You do not need a local toolchain to experiment with Blood 0.0.25. Alongside the native CLI (`blood new`, `blood test`, `blood run`), Blood's compiler and interpreter also run inside a browser Web Worker compiled to WebAssembly (`blood-wasm`), powering interactive notebooks such as **Blood Notebook** and companion study guides like **Thinking in Blood**.

## Predict, Run, Compare

Interactive notebooks change how you learn a typed systems language:

1. **Predict before executing.** Read a short expression or function and decide whether the type checker will accept it and what value it will return.
2. **Run a single cell or replay from the top.** Earlier definitions carry forward across cells. Editing an earlier cell invalidates downstream results so you never mistake stale output for live behavior.
3. **Keep deliberate rejections.** Testing a line that *should* fail type checking—such as a missing `needs` capability or a moved value—builds intuition for the compiler's rules faster than only running valid code.

## REPL Commands & Multi-Input Cells

Inside a Blood REPL or notebook code cell, you can evaluate standalone expressions, declare functions or structs, or run `test` blocks.

| Feature | Syntax / Command | Purpose |
| :--- | :--- | :--- |
| Inspect bindings | `:list` | Display definitions currently active in the session |
| Inspect inferred type | `:type 1i64` | Print the resolved static type of an expression |
| Separate inputs in one cell | `// %%` | Split multiple declarations and a final expression within one cell |
| Portable source save | `.bloodnb` | Download source-only notebook cells for version control or sharing |
| Offline distribution | Export HTML | Bundle the notebook cells together with the WebAssembly compiler |

When moving a snippet from a notebook cell into a standalone `.blood` file, wrap executable statements inside `pub fn main()` or a `test "..." { ... }` block.

## Why Bare Integer Literals Need a Type Context

One of the first surprises in both the REPL and source files is that Blood gives bare integer literals **no default integer type**. Unlike languages that silently default unsuffixed integers to `i32` or `i64`, Blood requires the type to come from at least one of three places:

- A numeric suffix (`7u64`, `42i64`, `255u8`)
- An explicit variable annotation (`let rows: u64 = 7`)
- A function parameter or return type context

```blood
pub fn main() {
    // One suffix propagates across the arithmetic expression:
    assert 7u64 * 12 - 2 == 82

    // Explicit binding annotation works the same way:
    let per_row: u64 = 12
    assert 7 * (per_row - 2) == 70
}
```

Avoiding silent defaults prevents accidental 32-bit overflow or signed/unsigned mismatches when code moves between 64-bit servers and `wasm32` targets.

## Browser Worker vs. Native CLI

Because the browser build executes inside a WebAssembly worker, its capability boundary differs from a native binary:

| Capability | Browser Notebook (`blood-wasm`) | Native CLI (`blood`) |
| :--- | :--- | :--- |
| Type checker, ownership & `where` checks | Full support | Full support |
| `std.sys.Clock` & `std.sys.Fs` | Simulated in-memory clock and disk | Real OS clock/filesystem or `MemFs`/`SimDisk` |
| TCP/UDP sockets, FFI & native GPU UI (`pkg/ui`) | Not available | Full support |
| Hardware instruction profiling (`blood profile`) | Not available | Full support |
| Memory footprint | Keep to one active desktop tab | Native incremental shared store |

Use browser notebooks for fast language exploration, type-system drills, and shareable lessons; switch to the native CLI whenever you need real I/O, multi-package workspaces, or `@budget` / `blood profile` measurements.
