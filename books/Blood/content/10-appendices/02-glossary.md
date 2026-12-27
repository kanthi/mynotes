# Glossary of Blood Concepts

Key terminology used across the Blood compiler, standard library, and verification toolchain.

## A–E

- **`@budget`**: Compile-time and profiler-enforced annotation (e.g., `@budget(max_heap_allocs: 0, max_buffer_copies: 0)`) that turns hidden allocations or copies on hot paths into build/test failures.
- **`@derive`**: Built-in compile-time code generator for common traits and contracts (`std.Json`, `cli.Command`, `std.SoA`, `http.Api`, `sql.Row`).
- **`@prelude`**: The minimal set of types automatically in scope without import headers (`Vec`, `Option`, `Result`, `Map`, `Ordering`, `NotFound`, `Eq`).
- **Arena (`std.mem.Arena`)**: A scoped bump allocator provided via `provide { std.mem.Arena }` that reclaims all temporary allocations in bulk when the scope exits.
- **`buf<T>`**: Blood's zero-reference-counted 24-byte contiguous buffer header (`{ ptr, len, cap }`).
- **Call-site `mut` / `move`**: Blood's rule that mutating or moving an argument into a free function must be marked explicitly at the call site (`f(mut x)`, `g(move y)`), making data flow visible when reading code.
- **Deterministic Simulation**: Executing concurrent tasks, clocks, disks, and filesystems under seeded deterministic layers (`std.tasks.Tasks.Deterministic`, `std.sys.Clock.Fixed`, `std.sim.SimDisk`, `std.sys.SimFs`) so bugs reproduce bit-for-bit.
- **`defer` / `errdefer`**: Scope-exit cleanup statements. `defer` runs on every exit path; `errdefer` runs only when the enclosing function exits via the `fails` channel.

## F–L

- **`fails { E }`**: The typed error channel in a function signature. Errors are propagated with `?`, defaulted with `??`, or intercepted with `try` / `catch`.
- **`from { ... }`**: Optional provenance annotation on a `view` return type indicating which input parameters the returned view borrows from.
- **`invalid_inout_argument`**: Compiler diagnostic (added in `v0.0.23`) rejecting `mut` passed on a non-place temporary expression rather than an addressable variable or field.
- **`layer`**: A concrete implementation of a `service` interface that may declare its own `needs { ... }` dependencies. Wired statically by `provide { ... }` in topological order with LIFO teardown.
- **Linear Type (`linear struct`, `?Discard`)**: A value that the compiler guarantees cannot be silently dropped. It must be consumed by a move-taking function (e.g., `close`, `commit`, `join`). Standard examples include `std.os.Fd`, `DirFd`, `Shared<T>`, `Task<T, E>`, `Channel<T>`, and `kv.KvDb`.
- **Linearizability (`verify.linearizable`)**: A concurrency correctness property proving that every concurrent execution history is equivalent to some valid sequential ordering consistent with real-time call/return order.

## M–S

- **`needs { S }`**: The typed capability/effect channel in a function signature declaring which services (such as `std.sys.Fs` or `sql.Db`) the function requires from its caller's environment.
- **Place Expression**: An addressable memory location (local variable, struct field, array/slice element) eligible to be passed as `mut`.
- **`provide { ... }`**: Lexical block that satisfies `needs { ... }` requirements by instantiating one or more `layer`s for the enclosed scope.
- **Refinement Type**: A type constrained by a boolean predicate (`type Month = u8 where self >= 1 && self <= 12`). Literals are verified at compile time; dynamic values are validated with `.check`.
- **Second-Class Closure (`second_class_closure`)**: A closure that borrows stack state without heap allocation and therefore cannot escape the lexical scope that created it.
- **`service`**: A named capability interface whose operations are invoked through dot paths and supplied by a `layer` in scope.
- **`SingleFlight`**: Concurrency deduplication primitive that coalesces simultaneous identical requests into a single in-flight execution.
- **SSO (Small String Optimization)**: Storing strings up to 23 bytes inline inside Blood's 24-byte `str` value with zero heap allocation.
- **Store (`~/.cache/blood/v1/ws/`)**: Blood's content-addressed workspace cache that stores compiled artifacts across builds and supports `--slot`, `--frozen`, and `--read-only-store`.
- **Structured Concurrency**: Concurrency model (`scope`, `fork`, `all`, `race`, `race_ok`, `with_timeout`) in which every spawned task is bound to a lexical scope and guaranteed to complete or cancel before that scope exits.

## T–Z

- **`Tape` (`std.Tape`)**: Deterministic pseudo-random byte/value stream passed into seeded property tests (`(seed: u64, mut random: std.Tape)`), enabling automatic counterexample shrinking and `--replay bt1_...` reproduction.
- **`verify.spec<M, S, A>`**: State-machine specification in `pkg/verify` pairing a reference model `M`, system state `S`, and actions `A` for exhaustive state exploration (`try_explore`), `liveness`, `conform`, and `linearizable` checks.
- **`view T` / `view str`**: Non-owning, second-class read-only borrow of a value or string slice—achieving zero-copy access without Rust-style explicit lifetime parameters (`'a`).
