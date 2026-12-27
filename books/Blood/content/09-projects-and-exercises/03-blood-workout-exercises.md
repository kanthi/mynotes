# Blood Workout: 25 Progressive Exercises

Use these 25 exercises to build muscle memory across every layer of Blood. Each tier builds on the previous one. Keep a scratch workspace open and run `blood check` and `blood test` after every exercise.

## Tier 1: Syntax, Values & Types (Exercises 1–5)

1. **No-Import Dot Paths**: Write a program that prints the current working directory and reads a file using explicit `std.sys.Fs` and `std.sys.Stdio` dot paths with zero import statements.
2. **Mutable-by-Default & Call-Site `mut`**: Write `fn swap<T>(mut a: T, mut b: T)` and call it with `swap(mut x, mut y)`. Then try passing a temporary expression like `swap(mut (x + 1), mut y)` and inspect the `invalid_inout_argument` diagnostic.
3. **Refinement Type for Ports**: Define `type Port = u16 where self >= 1 && self <= 65535`. Verify that `let p: Port = 0;` fails at compile time, and write a function that parses a runtime `u16` via `Port.check`.
4. **Exhaustive Enum Matching**: Model an `HttpStatus` enum (`Ok`, `Redirect(str)`, `ClientError(u16)`, `ServerError(u16, str)`) and write a formatter returning a human-readable summary with exhaustive `match`.
5. **SSO vs. Heap `str` Awareness**: Build a benchmark or small test comparing short strings (`<= 23` bytes, inline SSO inside the 24-byte `str`) against long strings (`> 23` bytes) and inspect byte slices with `std.text.into_bytes`.

## Tier 2: Ownership, Views & Linear Resources (Exercises 6–10)

6. **Explicit `move` Transfer**: Write a function `fn consume_buffer(move data: Vec<u8>) -> u64` that computes a checksum and drops the buffer. Confirm the compiler rejects using `data` after `move data`.
7. **Zero-Copy `view str` Tokenizer**: Implement a CSV row splitter that returns `Vec<view str>` referencing the original line without allocating owned substrings. Use `from { line }` if multiple input views are present.
8. **`get_view` vs. `get`**: Given a `Vec<str>`, write two functions: one that inspects the longest entry using `get_view` (zero clones) and one that returns an owned copy using `get`. Guard the inspection function with `@budget(max_heap_allocs: 0)`.
9. **Custom Linear Resource (`?Discard`)**: Define a `linear struct Transaction` that must be consumed by either `commit(move tx)` or `rollback(move tx)`. Verify that dropping `tx` on an early-return path triggers a compile-time error, and fix it with `errdefer`.
10. **Arena Scoped Scratchpad**: Use `provide { std.mem.Arena }` to build a temporary AST or graph during a single request, return only an owned summary struct, and verify the arena reclaims all scratch memory on scope exit.

## Tier 3: Effects, Errors & Layer Composition (Exercises 11–15)

11. **Dual Channels (`needs` + `fails`)**: Write a `load_config(path: view str) -> Config needs { std.sys.Fs } fails { ConfigError }` function that distinguishes `NotFound` from `ParseError` using `?` and `catch`.
12. **Custom Service & Two Layers**: Define a `service Notifier { fn send(msg: view str) fails { NotifyError }; }`. Implement `ConsoleNotifier` (needs `std.sys.Stdio`) and `RecordingNotifier` (stores messages in memory for tests).
13. **Topological Layer Stack**: Create a 3-layer stack (`Clock` -> `AuditLog` -> `BillingService`) and verify with `provide { ... }` that layers initialize in dependency order and tear down in LIFO order.
14. **Deterministic Clock Testing**: Write a rate-limiter service that depends on `std.sys.Clock`. Test window expiration deterministically using `std.sys.Clock.Fixed` without calling `sleep`.
15. **Simulated Disk Failures**: Write an append-only journal using `std.sys.Fs` and test crash recovery under `std.sim.SimDisk` / `std.sys.SimFs` by injecting a write fault mid-flush.

## Tier 4: Concurrency & Verification (Exercises 16–20)

16. **Structured `scope` & `fork`**: Spawn three worker tasks inside a `scope` that compute partial sums of a slice, join them before the scope exits, and confirm no background task can outlive the borrowed slice.
17. **`race_ok` with `with_timeout`**: Query two simulated mirror services with `race_ok`, wrapped in `with_timeout`, so the first successful response wins and the slower branch is cancelled cleanly.
18. **Lock Discipline with `Mutex.with`**: Guard a shared counter map with `std.sync.Mutex.with` and `try_with`, proving that the lock cannot be forgotten across `?` early returns.
19. **Seeded Property Test & Shrinking**: Write a property test `(seed: u64, mut random: std.Tape)` for a custom `encode`/`decode` roundtrip. Deliberately plant a bug for inputs containing `\0`, watch Blood shrink the counterexample, and replay it with `blood test --replay bt1_...`.
20. **State-Machine Conformance (`pkg/verify`)**: Write a `verify.spec<Model, State, Action>` for a bounded queue (push/pop/len), run `try_explore` to check invariants across reachable states, and verify `liveness` so a drained queue always accepts new pushes.

## Tier 5: Metaprogramming, Tooling & Performance (Exercises 21–25)

21. **Data-Oriented `@derive(std.SoA)`**: Convert an Array-of-Structs particle system (`Vec<Particle>`) into a Struct-of-Arrays layout using `@derive(std.SoA)` and compare cache behavior and cycle counts with `blood profile --save` and `--compare`.
22. **Full-Stack `@derive(http.Api)` + `sql.Row`**: Build a two-endpoint key-value service (`PUT /kv/{k}`, `GET /kv/{k}`) backed by `sql.sqlite.Memory` and tested through `http.Call.Loopback`.
23. **SingleFlight Deduplication**: Wrap an expensive simulated lookup in `SingleFlight` and prove under `std.tasks.Tasks.Deterministic` that 10 concurrent callers trigger only 1 underlying fetch.
24. **Agent-Ready Diagnostics Workflow**: Run `blood map --sig`, `blood show --docs`, `blood --json check`, and `blood lint --json` on your project, and parse the `schema_version: 1` JSON output to summarize warnings by file.
25. **Cross-Compilation to WebAssembly**: Compile a pure computational module (no host `std.sys.Fs` effects) with `blood build --target wasm32` and measure the gzipped `.wasm` binary size.

## Suggested Study Pace

- **Week 1**: Tiers 1–2 (master ownership, `view`, linear types, and `@budget`).
- **Week 2**: Tiers 3–4 (master `service`/`layer`, deterministic test layers, structured concurrency, and `pkg/verify`).
- **Week 3**: Tier 5 + both capstone projects (`logscan` and `taskapi`).
