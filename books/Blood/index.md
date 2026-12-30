# Blood Programming Language

A comprehensive, 7-volume curriculum for **[Blood](https://blood-lang.org/)** (`anomalyco/blood`), a systems programming language built by Anomaly that compiles to native machine code and WebAssembly with no garbage collector, no lifetime annotation syntax, explicit typed effects, and built-in verification.

> [!WARNING]
> **Early Pre-Alpha Status (v0.0.25, December 2026):** Blood is under rapid development with no backward-compatibility guarantee before 1.0. Its ownership checker has known pre-alpha gaps, and its cryptography and TLS packages (`std.crypto`, `pkg/tls`, `pkg/http/tls`, `pkg/jwt`, `pkg/bls`, `pkg/kzg`, `pkg/merkle`, `pkg/secp256k1`) are unaudited. Do not use Blood's crypto or TLS in production; use this book to learn the language, build tools, run experiments, and study its compiler and verification architecture.

> [!NOTE]
> **Disambiguation:** There are two open-source systems languages named Blood on GitHub. This book covers **`anomalyco/blood`** ([blood-lang.org](https://blood-lang.org/), MIT-licensed, self-hosted, with `needs`/`provide` effects, origin-inferred ownership, `@derive`, and `pkg/ui`), not the separate research compiler `jkindrix/blood`.

## Multi-Volume Syllabus

| Volume & Track | Chapters | Core Topics |
| :--- | :--- | :--- |
| **Volume I: Core Blood & Memory Foundations** | | |
| [Getting Started & Architecture](content/01-getting-started/01-why-blood-and-architecture.md) | 4 chapters | Design philosophy, store-backed incremental compiler, installation, CLI, packages, workspaces, capability boundaries & WebAssembly browser notebooks/REPL |
| [Language Foundations & Refinement Types](content/02-language-foundations/01-values-types-and-control-flow.md) | 6 chapters | Import-free dot paths, `@prelude`, structs, enums, `match`, `where` refinement types, `.check`, traits, generics, collections, UTF-8 byte budgets, checked decimal parsing & making illegal states unrepresentable |
| [Ownership, Views & Linear Types](content/03-ownership-and-memory/01-ownership-without-lifetimes.md) | 3 chapters | Call-site `mut`/`move`, `view T` & `from { ... }`, `linear` (`?Discard`), `defer`/`errdefer`, `Arena`, 24-byte zero-RC/SSO layout & zero-copy patterns |
| **Volume II: Data Structures & Algorithms** | | |
| [Data Structures & Algorithms in Blood](content/11-data-structures-and-algorithms/01-stacks-queues-and-ring-buffers.md) | 7 chapters | Zero-alloc ring buffers, arena-backed trees/heaps/tries, graphs/Dijkstra/toposort, sorting, binary search, Bloom filters, invariants, [wrapping counters](content/11-data-structures-and-algorithms/06-wrapping-sequence-numbers.md) & [duplicate windows](content/11-data-structures-and-algorithms/07-exact-duplicate-window.md) |
| **Volume III: Effects, Concurrency & Verification** | | |
| [Typed Effects & Mock-Free Testing](content/04-effects-and-errors/01-typed-effects-needs-and-fails.md) | 4 chapters | `needs { ... }`, `fails { ... }`, `service`, `layer`, `provide { ... }`, `MemFs`/`SimFs`/`Clock.Fixed`/`SimDisk`, multi-layer service architecture & capabilities vs. algebraic effects |
| [Structured Concurrency & Built-In Verification](content/05-concurrency-and-verification/01-structured-concurrency.md) | 5 chapters | `scope`, `fork`, `all`, `race`, `Tasks.Deterministic`, `std.Tape` property tests & shrinking, `pkg/verify` model checking, deterministic simulation, parallel algorithms & formal proofs with Lean 4 |
| **Volume IV: Systems, Networking & Distributed Infra** | | |
| [Systems Programming & Networking](content/12-systems-and-networking/01-file-descriptors-safe-io-and-wal.md) | 5 chapters | Linear `Fd`/`DirFd` & WAL crash recovery (`SimDisk`), TCP/UDP binary wire framing, HTTP resilience (`SingleFlight`, `race_ok`, `with_timeout`), process supervisors & streaming UTF-8 records |
| [Distributed Systems & Simulation](content/13-distributed-systems/01-rate-limiting-circuit-breakers-and-retries.md) | 3 chapters | Token-bucket rate limiters & circuit breakers (`Clock.Fixed`), consistent hashing & SQLite idempotency keys, deterministic 3-node consensus simulation |
| **Volume V: Metaprogramming, Apps & Targets** | | |
| [Metaprogramming & Batteries-Included Stack](content/06-metaprogramming-and-batteries/01-compile-time-derive.md) | 4 chapters | `@derive` (`std.Json`, `cli.Command`, `std.SoA`, `http.Api`, `sql.Row`), `bsqlite`/`pg`/`redis`, `grpc`/`jsonrpc`/`otel`/`metrics`, `std.compress`, `Env.Test` & `Stdio.Capture` |
| [Native GPU UI, WebAssembly & Production Readiness](content/07-native-ui-and-webassembly/01-native-gpu-ui.md) | 3 chapters | `pkg/ui` native GPU apps, `wasm32` 6-workload size audit, `blood-tools` CLI suite (`bgrep`, `bfd`, `bdu`, `bjq`, `bawk`), niche optimization & cross-platform targets |
| **Volume VI: Performance, Internals & AI Workflows** | | |
| [Performance, Internals & Security](content/08-performance-and-compiler-internals/01-store-internals-and-caching.md) | 4 chapters | Shared store (`~/.cache/blood/v1/ws/`), `blood profile` & `@budget`, AI agent inner loop, `std.Unsafe` confinement, `caps`/`allow_ffi`, `std.SecureMap` & hardening |
| **Volume VII: Live Projects, System Design & Reference** | | |
| [Live Projects & Practice Labs](content/09-projects-and-exercises/01-project-log-scanner-cli.md) | 9 chapters | 8 live projects (`logscan`, `bgrep`/`bwc`, `taskapi`, site checker, WAL KV store, job runner, URL shortener, HTTP load tester) + 25 progressive exercises |
| [System Design in Blood](content/14-system-design/01-distributed-rate-limiter.md) | 6 chapters | Distributed rate limiter, politeness-aware web crawler, outbox notification pipeline, verified double-entry payment ledger, SoA metrics ingestor & multi-tenant job control plane |
| [Appendices & Quick Reference](content/10-appendices/01-syntax-and-cli-cheat-sheet.md) | 3 chapters | Syntax & CLI cheat sheet, Glossary of Blood concepts, Releases (`v0.0.19`–`v0.0.25`) & `blood rewrite` migration guide |

## How to Run the Examples

Create a scratch project with Blood 0.0.25. Replace the generated `main.blood` at the package root for a complete program, or add `test` blocks below its existing definitions.

```bash
curl -fsSLO https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh && sh install.sh
export PATH="$HOME/.blood/bin:$PATH"
blood new hello && cd hello
blood test
blood run
```

For examples that use first-party packages (`sql`, `sql.sqlite`, `http`, `verify`, `cli`, `ui`), add the dependency in your project with `blood pkg add <name>` as noted in each chapter.
