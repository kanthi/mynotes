# Flagship CLI Suite, Benchmarks & Cross-Platform Targets

Before Blood's compiler source even opened to the public in December 2026, Anomaly shipped **five pure-Blood, zero-`unsafe` CLI replacements** (`apps/`) as live proof of the language's code generation and memory discipline.

## The Official `blood-tools` CLI Suite

All five utilities are written in safe Blood and installable via Homebrew (`brew install anomalyco/tap/blood-tools`) or standalone installers from `blood-lang.org`:

| Tool | Drop-In For | Project-Reported Headline Benchmark |
| :--- | :--- | :--- |
| **`bgrep`** | `rg` (`ripgrep`) | **2.37x faster** than `ripgrep 14` on 50 MB log regex search (`36.3 ms` vs `86.2 ms`), with pure-Blood `-z` decompression |
| **`bfd`** | `fd` | **1.88x faster** than `fd`, using **3.58x less RAM** |
| **`bdu`** | `du` / `dua` / `dust` | **1.12x faster** than `dua`, using **12.6x less RAM** than `dust` |
| **`bjq`** | `jq` / `jaq` | **7.28x faster** than `jaq` (**14.96x** on NDJSON; **15x faster** than `jq` on a 15 MB JSON file) |
| **`bawk`** | `gawk` / `mawk` | **3.04x faster** than the fastest rival |

### Additional Native Benchmarks (`blood-lang.org`)

- **JSON stream parsing**: **1.42x faster** than `simdjson` on the `gsoc` JSON stream.
- **Deflate compression**: **1.38x faster** than `libdeflate` at level 6, producing **1.1% smaller** files.
- **Float parsing**: **1.40x faster** than `fast_float` with identical results.
- **JPEG decoding**: **1.23x faster** than `libjpeg-turbo` on a 4K JPEG with identical pixels.

## WebAssembly Binary Size Audit (6 Workloads)

Blood compiles freestanding `wasm32-unknown-unknown` modules using `wasm-ld`. Across a single reproducible module combining six real workloads (CSV parsing, CSV counting, multi-pattern regex, NDJSON decoding, BLAKE3, and SHA-256) with SIMD enabled and zero host imports, Blood (`0.0.18`) produces **25%–27% (1.36x) smaller gzipped binaries** than stock Rust (`1.100.1`):

| Build Mode | Blood Raw (B) | Rust Raw (B) | Blood Gzip (B) | Rust Gzip (B) |
| :--- | :---: | :---: | :---: | :---: |
| **Speed (`opt-level=3`)** | 228,558 | 255,238 | **70,195** | 95,585 |
| **Size (`--opt z` / `opt-level="z"`)** | 154,361 | 200,803 | **56,040** | 74,777 |
| **Size + `wasm-opt -Oz`** | 140,377 | 175,300 | **52,093** | 71,464 |

> [!NOTE]
> The official WebAssembly benchmark notes that speed comparisons are intentionally omitted pending re-measurement, and Rust's figures use its stock standard library rather than a custom size-tuned `build-std` rebuild.

## Niche Optimization & Compiler Backends

Two compiler-level engineering details explain why Blood binaries stay both small and fast:

- **Refinement-driven niche optimization**: Because `type Month = u8 where self >= 1 && self <= 12` excludes `0` and `13..=255`, the compiler stores the `Option.None` discriminant in an unused bit pattern—shrinking `Option<Month>` from **2 bytes to 1 byte**.
- **Self-hosting multi-backend pipeline**: Blood's self-hosting compiler (~3.6M lines, with a 0.2s single-function incremental `blood check`) compiles through ownership verification into **LLVM** as well as Blood's own native **`x64`** and **`arm64`** backends. Windows x86-64 CI already passes a two-stage byte-for-byte self-host bootstrap.

## Platform Requirements, CPU Targets & Editor Support

| Platform | Requirements |
| :--- | :--- |
| **macOS** | macOS 15+ on Apple Silicon; Xcode Command Line Tools (16.3+ for `pkg/ui`) |
| **Linux x86-64** | `glibc 2.27+`, Clang 16+ (19+ + Vulkan + `wgpu-native v29` + Wayland/XCB/FreeType/HarfBuzz/Fontconfig for `pkg/ui`), Haswell / Zen or newer |
| **Linux arm64** | `glibc 2.27+`, Clang 16+, Graviton2 / Raspberry Pi 5 or newer |
| **Windows x86-64** | Windows 10/11 (experimental throughout `0.x`) |

- **Older CPUs**: Set `BLOOD_CPU=generic` to emit portable binaries without modern SIMD instruction assumptions.
- **Upgrades & toolchain pinning**: Run `blood update` on macOS/Linux; Blood automatically downloads a project's pinned compiler version without phoning home or sending telemetry.
- **Editors & AI Agents**: Official LSP and editor integrations ship under `editors/` for **VS Code, Zed, Neovim, and Sublime Text**, alongside `skills/blood/SKILL.md` for coding agents.
