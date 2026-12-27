# Why Blood & Store-Backed Architecture

Blood (`anomalyco/blood`, [blood-lang.org](https://blood-lang.org/)) is a self-hosting, MIT-licensed systems programming language built by Anomaly (the creators of OpenCode). It compiles to native machine code and WebAssembly via LLVM (`-O3` in release mode) with no garbage collector, no hidden reference counting, no `'a` lifetime annotations, and zero `unsafe` blocks in user code or external packages.

> [!WARNING]
> Blood is in **early pre-alpha** (v0.0.24 as of December 2026) with no backward-compatibility guarantee before 1.0. The ownership checker still has documented pre-alpha gaps, and the cryptography and TLS packages (`std.crypto`, `pkg/tls`, `pkg/http/tls`, `pkg/jwt`, `pkg/bls`, `pkg/kzg`, `pkg/merkle`, `pkg/secp256k1`) are unaudited. Do not use them in production.

## Why Build Another Systems Language?

Blood is designed around four concrete engineering bottlenecks that slow down both human developers and autonomous coding agents in large systems codebases:

1. **Slow incremental feedback:** File- and crate-level compilation forces multi-second `check` and `test` loops after a single-line edit.
2. **Ambient side effects:** Functions that silently read the clock, touch the filesystem, or open sockets require mocking frameworks or Docker containers to test deterministically.
3. **Lifetime annotation cascades:** Explicit `'a` lifetime parameters leak across struct definitions, trait bounds, and callers whenever a refactor introduces a borrowed slice.
4. **Dependency sprawl:** Pulling hundreds of third-party crates for JSON, HTTP, SQLite, regex, and compression expands supply-chain risk and build times.

Blood addresses all four at the language and toolchain level: a definition-addressed incremental store, static capability layers (`needs` / `provide`), origin-inferred ownership without lifetime syntax, and a batteries-included first-party package set (`pkg/`).

## The Store-Backed Incremental Compiler

Traditional compilers treat source files as the unit of compilation. Blood instead maintains a local definition store that automatically syncs `.blood` edits, hashes every definition individually, and separates a function's **signature hash** from its **body hash**.

![Blood Store-Backed Incremental Compilation](../../images/diagram-store-pipeline.svg)

This separation drives two dramatic speedups:

- **Body-only edits:** When you edit a function body without changing its signature, Blood reuses type checks for all callers and re-runs only the tests reachable from that function.
- **Signature edits:** When a function's parameter list, return type, `needs`, or `fails` clause changes, Blood rechecks only its direct callers and re-runs affected tests.

In Anomaly's own 3.6-million-line Blood repository (containing the self-hosting compiler, standard library, first-party packages, and CLI tools), checking a one-line edit to a compiler function takes roughly **0.2 seconds**.

### Example: How Edits Propagate Through a Call Graph

Consider this small e-commerce pricing chain. Paste it into a Blood project and run `blood test`:

```blood
fn price(qty: u64) -> u64 {
    if qty >= 10 { 20 } else { 25 }
}

fn subtotal(qty: u64) -> u64 {
    price(qty) * qty
}

fn price_tag(qty: u64) -> str {
    "${price(qty)} USD each"
}

fn with_tax(qty: u64) -> u64 {
    subtotal(qty) * 108 / 100
}

fn shipping(qty: u64) -> u64 {
    if subtotal(qty) >= 50 { 0 } else { 8 }
}

fn receipt(qty: u64) -> str {
    "total: ${with_tax(qty) + shipping(qty)} USD"
}

test "test_price_tag" {
    assert price_tag(10) == "20 USD each"
}

test "test_shipping" {
    assert shipping(1) == 8
    assert shipping(3) == 0
}

test "test_receipt" {
    assert receipt(1) == "total: 35 USD"
}
```

Watch what the incremental store does under two different edits:

- **Edit `subtotal`'s body** (for example, adding a 10% discount `price(qty) * qty * 9 / 10`): callers `with_tax` and `shipping` reuse their cached type checks. Only `test_receipt` and `test_shipping` rerun; `test_price_tag` is skipped completely.
- **Change `price`'s signature** (for example, adding a default parameter `bulk_at: u64 = 10`): Blood rechecks direct callers `subtotal` and `price_tag`, and reruns `test_receipt`, `test_shipping`, and `test_price_tag`.

## Blood vs Rust, Zig, and Go

Blood occupies a distinct design point among modern systems languages:

| Systems Axis | Blood (v0.0.24, pre-alpha) | Rust (stable) | Zig (0.x) | Go (1.x) |
| :--- | :--- | :--- | :--- | :--- |
| Memory model | Origin-inferred ownership + arenas; zero GC, zero RC | Borrow checker + `'a` lifetimes; zero GC | Manual + explicit `Allocator` + `defer` | Tracing concurrent GC |
| Linear types | First-class (`linear struct`, `?Discard`) | Affine only (`Drop` runs implicitly) | None (`defer` discipline) | None (`defer` discipline) |
| Unsafe escape hatch | Zero `unsafe` in user & external packages (`std.Unsafe` restricted) | `unsafe { ... }` anywhere | Raw pointers / `@ptrCast` anywhere | `unsafe.Pointer`, cgo |
| Side effects & I/O | Static `needs { S }` + `provide { L }` layers | Ambient I/O unless wrapped in traits | Ambient I/O / explicit `Io` | Ambient I/O + interfaces |
| Error handling | Typed `fails { E }`, `?`, `??`, exhaustive `try`/`catch` | `Result<T, E>` + `?` | Error unions (`!T`) + `try`/`catch` | Multiple return `(T, error)` |
| Concurrency | Scoped (`scope`, `race`, `all`) + swappable `Tasks.Deterministic` | `thread::scope` + async runtimes | OS threads / explicit I/O | Goroutines + channels |

## Headline Benchmarks at a Glance

Official benchmarks on [blood-lang.org](https://blood-lang.org/) compare pure-Blood tools and standard library codecs (with zero `unsafe` blocks) against established C, C++, and Rust baselines:

- **Regex log search (`bgrep`):** 2.37x faster than `ripgrep` 14 on a 50 MB log file (36.3 ms vs 86.2 ms, single-threaded).
- **JSON filtering (`bjq`):** 15x faster than `jq` on a 15 MB JSON file; `std.json` is 1.42x faster than `simdjson` on the `gsoc` JSON stream.
- **Compression (`std.compress`):** 1.38x faster than `libdeflate` at level 6 with a 1.1% smaller output.
- **Float parsing:** 1.40x faster than `fast_float` on map coordinates with identical results.
- **Image decoding:** 1.23x faster than `libjpeg-turbo` decoding a 4K JPEG with identical pixels.
- **WebAssembly size:** 1.36x smaller (25%–27% smaller after gzip) than an equivalent production-optimized Rust WASM module across six workloads.

For an honest methodology breakdown—including where Blood still trails Cargo and C compilers—see [WebAssembly & Benchmark Audit](../07-native-ui-and-webassembly/02-webassembly-and-benchmarks.md).

## Next Steps

Install the compiler and create your first project in [Installation, Projects & the Blood CLI](02-installation-and-tooling.md).
