# WebAssembly, Benchmarks & Security Boundaries

Blood compiles to freestanding WebAssembly (`--target wasm32`, requiring `wasm-ld`) in addition to native machine code for macOS, Linux, and Windows. The interactive fluid simulation on [blood-lang.org](https://blood-lang.org/) runs Blood physics code compiled to WebAssembly and renders it via WebGL2 in the browser.

## Why Blood WebAssembly Modules Are 25%–27% Smaller Than Rust

In Blood's reproducible WebAssembly benchmark (`bench/wasm/`), a single module exporting six real workloads (`csv_parse`, `csv_count`, `regex_teddy`, `json_ndjson`, `blake3_4mb`, `sha256_4mb`) with identical C ABI exports and verified FNV-1a-64 output checksums compiles **25%–27% smaller after gzip compression** (1.36x smaller) than the equivalent production-optimized Rust module (`opt-level=3`, `lto=fat`, `panic=abort`, `strip=symbols`).

Three architectural choices explain the size advantage:

1. **Lean freestanding LLVM IR** with zero host-runtime imports.
2. **Reduced monomorphization bloat** across Blood's first-party `std` and `pkg/` libraries.
3. **Minimal formatting and panicking machinery** linked into the final `.wasm` binary.

## Honest Benchmark Audit: Wins, Methodology & Where Blood Trails

Blood's benchmark repository (`anomalyco/blood-benchmarks`) publishes reproducible JSON receipts, hardware instruction counters (`instructions:u`), parity checks, and explicit losses. Every `.blood` benchmark file (113 files) contains **zero `unsafe` blocks**.

> [!NOTE]
> **Methodology Caveat:** Published v0.0.17 receipts were measured on a shared 8-vCPU cloud VM (AMD EPYC 9554P) and are tagged **exploratory** (not bare-metal publishable). Always benchmark your own workloads on target hardware using `blood build --release` (`LLVM -O3`) and `blood profile`.

### Verified Wins (v0.0.17 Exploratory Receipts)

| Workload | Blood | Rival Baseline | Relative Speedup |
| :--- | :--- | :--- | :--- |
| 4K PNG decode (photo, x5) | 272.1 ms | 882.2 ms (`libpng 1.6.43`) | **3.24x faster** (1.76B vs 5.15B insns) |
| 4K PNG encode (photo, x1) | 305.6 ms | 3,870 ms (`libpng 1.6.43`) | **12.7x faster** (-10.5% smaller output) |
| 4K WebP VP8L decode (UI, x10) | 184.0 ms | 245.9 ms (`libwebp 1.3.2`) | **1.34x faster** |
| `gsoc-2018.json` stream (`std.json.Pull`) | 17.57 ms | 25.14 ms (`simdjson` OD reuse) | **1.43x faster** (13.6x vs Go) |
| `citm_catalog.json` typed (`@derive(std.Json)`) | 22.30 ms | 28.55 ms (`yyjson` pool) | **1.28x faster** (8.45x vs Go) |
| 50 MB log regex (`bgrep`) | 36.3 ms | 86.2 ms (`ripgrep 14`, 1 thread) | **2.37x faster** |
| 1.045M LOC mid-chain body edit (`blood check`) | 80.53 ms | 7,568 ms (`cargo check --workspace`) | **94.0x faster** (incremental store vs batch Cargo) |

### Honest Trade-Offs (Where Blood Still Trails)

- **Full cold dev/release compilation:** Full codegen builds currently trail Cargo (`0.08x`–`0.67x`), and targeted single-crate leaf test runs (`cargo test -p pkg_49 --lib` at 667.3 ms) can still beat Blood's 1,056 ms.
- **Tight numerical kernels:** Micro-benchmarks like `spectral-norm` trail `clang-23` (`0.83x`).

## Pre-Alpha Security & Production Boundaries

Before choosing Blood for any real project, keep four official boundaries front and center:

1. **No backward compatibility before 1.0:** Rapid pre-alpha releases (v0.0.19 through v0.0.25 in December 2026 alone) include breaking syntax, cache format, and stdlib changes—use `blood update` and `blood rewrite --to <ver>` when upgrading.
2. **Ownership checker is hardening:** While v0.0.24–v0.0.25 closed multiple soundness bugs and loop-body `view_escapes` regressions, the checker is not yet a Rust-hardened memory proof.
3. **Unaudited cryptography and TLS:** Never deploy `std.crypto`, BLAKE3 in `std.hash`, `pkg/tls`, `pkg/http/tls`, `pkg/jwt`, `pkg/bls`, `pkg/kzg`, `pkg/merkle`, or `pkg/secp256k1` in production. Terminate TLS in front of Blood (Caddy, nginx, HAProxy, Cloudflare) or link an audited native library over FFI.
4. **Untrusted caches:** Never run against a `.blood/` cache committed inside an untrusted repository.

## Additional Official Resources

- **Official Website & Interactive Demos:** [blood-lang.org](https://blood-lang.org/)
- **Release Changelog & Checksums:** [blood-lang.org/changelog](https://blood-lang.org/changelog)
- **Compiler, Stdlib & Official Skill (`skills/blood/SKILL.md`):** [github.com/anomalyco/blood](https://github.com/anomalyco/blood)
- **Packages & Community Directory:** [blood.so](https://blood.so/)
