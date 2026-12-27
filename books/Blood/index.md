# Blood: Systems Programming with Typed Effects & Verification

A comprehensive, 7-volume curriculum for **[Blood](https://blood-lang.org/)** (`anomalyco/blood`), a systems programming language built by Anomaly that compiles to native machine code and WebAssembly with no garbage collector, no lifetime annotation syntax, explicit typed effects, and built-in verification.

> [!WARNING]
> **Early Pre-Alpha Status (v0.0.24, December 2026):** Blood is under rapid development with no backward-compatibility guarantee before 1.0. Its ownership checker has known pre-alpha gaps, and its cryptography and TLS packages (`std.crypto`, `pkg/tls`, `pkg/http/tls`, `pkg/jwt`, `pkg/bls`, `pkg/kzg`, `pkg/merkle`, `pkg/secp256k1`) are unaudited. Do not use Blood's crypto or TLS in production; use this book to learn the language, build tools, run experiments, and study its compiler and verification architecture.

> [!NOTE]
> **Disambiguation:** There are two open-source systems languages named Blood on GitHub. This book covers **`anomalyco/blood`** ([blood-lang.org](https://blood-lang.org/), MIT-licensed, self-hosted, with `needs`/`provide` effects, origin-inferred ownership, `@derive`, and `pkg/ui`), not the separate research compiler `jkindrix/blood`.

## Multi-Volume Syllabus

| Volume & Track | Chapters | Core Topics |
| :--- | :--- | :--- |
| **Volume I: Core Blood & Memory Foundations** | | |
| [Getting Started & Architecture](content/01-getting-started/index.md) | 3 chapters | Design philosophy, store-backed incremental compiler, installation, CLI, packages, workspaces & capability boundaries |
| [Language Foundations & Refinement Types](content/02-language-foundations/index.md) | 3 chapters | Import-free dot paths, `@prelude`, structs, enums, `match`, `where` refinement types, `.check`, traits, generics & collections |
| [Ownership, Views & Linear Types](content/03-ownership-and-memory/index.md) | 3 chapters | Call-site `mut`/`move`, `view T` & `from { ... }`, `linear` (`?Discard`), `defer`/`errdefer`, `Arena`, 24-byte zero-RC/SSO layout & zero-copy patterns |
| **Volume II: Data Structures & Algorithms** | | |
| [Data Structures & Algorithms in Blood](content/11-data-structures-and-algorithms/index.md) | 4 chapters | Zero-alloc ring buffers, arena-backed trees/heaps/tries, graphs/Dijkstra/toposort, sorting, binary search & Bloom filters |
| **Volume III: Effects, Concurrency & Verification** | | |
| [Typed Effects & Mock-Free Testing](content/04-effects-and-errors/index.md) | 3 chapters | `needs { ... }`, `fails { ... }`, `service`, `layer`, `provide { ... }`, `MemFs`/`SimFs`/`Clock.Fixed`/`SimDisk`, multi-layer service architecture |
| [Structured Concurrency & Built-In Verification](content/05-concurrency-and-verification/index.md) | 3 chapters | `scope`, `fork`, `all`, `race`, `Tasks.Deterministic`, `std.Tape` property tests & shrinking, `pkg/verify` model checking, deterministic simulation & linearizability |
| **Volume IV: Systems, Networking & Distributed Infra** | | |
| [Systems Programming & Networking](content/12-systems-and-networking/index.md) | 4 chapters | Linear `Fd`/`DirFd` & WAL crash recovery (`SimDisk`), TCP/UDP binary wire framing, HTTP resilience (`SingleFlight`, `race_ok`, `with_timeout`), process supervisors |
| [Distributed Systems & Simulation](content/13-distributed-systems/index.md) | 3 chapters | Token-bucket rate limiters & circuit breakers (`Clock.Fixed`), consistent hashing & SQLite idempotency keys, deterministic 3-node consensus simulation |
| **Volume V: Metaprogramming, Apps & Targets** | | |
| [Metaprogramming & Batteries-Included Stack](content/06-metaprogramming-and-batteries/index.md) | 3 chapters | `@derive` (`std.Json`, `cli.Command`, `std.SoA`, `http.Api`, `sql.Row`), `bsqlite`, `pkg/http` loopback testing, CLIs, TUIs & data formats |
| [Native GPU UI, WebAssembly & Production Readiness](content/07-native-ui-and-webassembly/index.md) | 2 chapters | `pkg/ui` native GPU apps (macOS/Linux/Web), `wasm32` compilation, benchmark audit, security boundaries |
| **Volume VI: Performance, Internals & AI Workflows** | | |
| [Performance & Compiler Internals](content/08-performance-and-compiler-internals/index.md) | 3 chapters | Shared store (`~/.cache/blood/v1/ws/`), `--slot`/`--frozen`/`--read-only-store`, `blood profile` & `@budget`, AI coding-agent inner loop (`--json`, `map`, `show`) |
| **Volume VII: Live Projects, System Design & Reference** | | |
| [Live Projects & Practice Labs](content/09-projects-and-exercises/index.md) | 9 chapters | 8 live projects (`logscan`, `bgrep`/`bwc`, `taskapi`, site checker, WAL KV store, job runner, URL shortener, HTTP load tester) + 25 progressive exercises |
| [System Design in Blood](content/14-system-design/index.md) | 6 chapters | Distributed rate limiter, politeness-aware web crawler, outbox notification pipeline, verified double-entry payment ledger, SoA metrics ingestor & multi-tenant job control plane |
| [Appendices & Quick Reference](content/10-appendices/index.md) | 3 chapters | Syntax & CLI cheat sheet, Glossary of Blood concepts, Releases (`v0.0.19`–`v0.0.24`) & `blood rewrite` migration guide |

## How to Run the Examples

Most examples in this book are self-contained `@test` blocks or `pub fn main()` programs. Create a scratch project once and paste examples into `src/main.blood`:

```bash
curl -fsSLO https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh && sh install.sh
export PATH="$HOME/.blood/bin:$PATH"
blood new hello && cd hello
blood test
blood run
```

For examples that use first-party packages (`sql`, `sql.sqlite`, `http`, `verify`, `cli`, `ui`), add the dependency in your project with `blood pkg add <name>` as noted in each chapter.
