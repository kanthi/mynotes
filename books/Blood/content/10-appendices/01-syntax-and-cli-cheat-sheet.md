# Syntax & CLI Cheat Sheet

A single-page desk reference for Blood's core syntax, ownership annotations, effect wiring, built-in test layers, and CLI commands (verified against `v0.0.25`).

## Core Language Syntax

| Construct | Example | Notes |
| --- | --- | --- |
| Binding | `let count = 0;` | Mutable by default; no `let mut` |
| Explicit path | `std.sys.Fs.read_text(p)` | No `import` / `use` headers; `@prelude` auto-available |
| Call-site `mut` | `swap(mut a, mut b)` | Required for free functions; methods infer `mut`; non-place rejected (`invalid_inout_argument`) |
| Call-site `move` | `consume(move buf)` | Transfers ownership; source unusable afterward |
| Borrowed view | `fn len(s: view str) -> u64` | Second-class borrow; optional `from { a, b }` |
| Linear struct | `linear struct Handle { ... }` | `?Discard`; must be explicitly consumed or handled via `defer`/`errdefer` |
| Refinement type | `type Month = u8 where self >= 1 && self <= 12;` | Checked on literals at compile time; `.check` at runtime |
| Effectful fn | `fn f(x: T) -> U needs { S } fails { E }` | Explicit capability and error channels |
| Error propagation | `let v = op()?;` / `op() ?? fallback` | `?` propagates; `??` unwraps with default; `try`/`catch` handles locally |
| Service & Layer | `service S { ... }` / `layer L for S needs { D }` | Static DI; topological init, LIFO teardown |
| Layer injection | `provide { L1, L2 } { ... }` | Scoped capability wiring |
| Arena scope | `provide { std.mem.Arena } { ... }` | Scoped bump allocation |
| Performance guard | `@budget(max_heap_allocs: 0, max_buffer_copies: 0)` | Enforces zero-alloc / zero-copy invariants |
| Built-in derives | `@derive(std.Json, cli.Command, std.SoA, http.Api, sql.Row)` | Compile-time code generation |

## Memory Representation Quick Facts

- **`buf<T>`**: 24-byte zero-RC header (`{ ptr, len, cap }`).
- **`str`**: 24-byte value with inline Small String Optimization (SSO) up to **23 bytes**; heap-allocated beyond 23 bytes.
- **`get_view` vs. `get`**: `get_view` borrows without copying; `get` clones an owned value.
- **Byte extraction**: `std.text.into_bytes` (added in `v0.0.24`) converts string data to bytes without manual loops.

## Built-In Test & Simulation Layers

| Production Capability | Deterministic Test Layer |
| --- | --- |
| `std.sys.Fs` | `std.sys.MemFs`, `std.sys.SimFs` |
| Disk / block I/O | `std.sim.SimDisk` |
| `std.sys.Clock` | `std.sys.Clock.Fixed` |
| Task scheduler | `std.tasks.Tasks.Deterministic` |
| HTTP transport | `http.Call.Loopback` |
| SQLite database | `sql.sqlite.Memory` |

## Concurrency & Verification Primitives

- **Structured concurrency**: `scope`, `fork`, `all`, `race`, `race_ok`, `with_timeout`.
- **Synchronization**: `std.sync.Mutex.with`, `std.sync.Mutex.try_with`, `SingleFlight`.
- **Property tests**: `@test fn prop(seed: u64, mut random: std.Tape)` with automatic shrinking, `--replay bt1_...`, and `--trace`.
- **Model checking (`pkg/verify`)**: `verify.spec<M, S, A>`, `try_explore`, `liveness`, `conform`, `linearizable`, `verify.property`, `verify.breaks`.

## Blood CLI Reference

| Command | Purpose |
| --- | --- |
| `blood check` | Typecheck, effect-check, and ownership-check workspace |
| `blood --json check` | Machine-readable diagnostics for editors and AI agents |
| `blood lint --json` | Structured lint report (`schema_version: 1`) |
| `blood build` | Compile native binary |
| `blood build --target wasm32` | Cross-compile to WebAssembly (`wasm-ld`) |
| `blood run -- <args>` | Build and execute binary |
| `blood test` | Run unit, property, and verification tests |
| `blood test --replay bt1_<token>` | Replay a shrunk failing property-test counterexample |
| `blood test --trace` | Emit execution trace for debugging failures |
| `blood profile --static` | Static allocation, copy, and `@budget` report |
| `blood profile --save <file>` | Save baseline performance profile |
| `blood profile --compare <file>` | Compare current build against a saved baseline |
| `blood profile --asm` | Inspect generated assembly for hot functions |
| `blood guide <topic>` | Built-in offline language and stdlib guide |
| `blood map --sig` | Emit compact symbol & signature map of the codebase |
| `blood show --docs <sym>` | Show documentation for a symbol or module |
| `blood rewrite --to <ver> --from <ver> --apply --allow-dirty` | Automated codemod across Blood releases |
| `blood rewrite --pass <name>` | Run a specific targeted rewrite pass |

## Cache & Store Controls

- **Default store location**: `~/.cache/blood/v1/ws/`
- **Environment variables**:
  - `BLOOD_CACHE_DIR` — override the shared workspace store path.
  - `BLOOD_CACHE_MAX_GB` — configure LRU eviction limit (default **10 GiB**).
- **Concurrency & CI flags**:
  - `--slot <name>` — isolate concurrent builds or agents in separate cache slots.
  - `--frozen` — fail if lockfile or store inputs would change.
  - `--read-only-store` — disallow writes to the shared store (ideal for CI and sandboxes).
