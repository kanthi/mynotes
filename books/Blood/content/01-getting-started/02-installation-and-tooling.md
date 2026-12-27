# Installation, Projects & the Blood CLI

Blood ships as a single self-contained toolchain binary (`blood`) that handles project creation, incremental checking, testing, linting, benchmarking, profiling, package management, code migrations, and Language Server Protocol (LSP) editor support. Blood sends no telemetry and never checks for updates automatically.

## Platform Requirements

| Platform | Requirements |
| :--- | :--- |
| **macOS** | macOS 15+ on Apple Silicon, Xcode Command Line Tools (`16.3+` required for `pkg/ui`) |
| **Linux x86-64** | `glibc 2.27+`, Clang 16+, Intel Haswell / AMD Zen or newer (set `BLOOD_CPU=generic` for older CPUs; musl is not supported) |
| **Linux arm64** | `glibc 2.27+`, Clang 16+, AWS Graviton2 / Raspberry Pi 5 or newer |
| **Windows x86-64** | Windows 10/11 (experimental in 0.x) |
| **WebAssembly** | `wasm-ld` installed on `PATH` |

## Installing Blood

On macOS and Linux, run the official install script:

```bash
curl -fsSLO https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh && sh install.sh
export PATH="$HOME/.blood/bin:$PATH"
blood --version
```

To upgrade later on macOS or Linux, run:

```bash
blood update --check   # inspect the latest release without downloading
blood update           # download via curl (or gh), verify SHA-256, and install
```

Blood automatically downloads the compiler version a project pins in its manifest if you do not already have it installed.

## Creating and Running Your First Project

Scaffold a new project, run its test suite, and execute `main`:

```bash
blood new hello && cd hello
blood test
blood run
```

A freshly generated Blood project has a minimal layout:

```text
hello/
├── package.blood       # package manifest, dependencies, compiler pin
└── main.blood          # entry point and inline test "..." blocks
```

> [!IMPORTANT]
> **Cache Location (v0.0.23+):** Starting in v0.0.23, Blood stores its workspace caches outside your repository in `~/.cache/blood/v1/ws/<key>/` (or `%LOCALAPPDATA%\blood\cache` on Windows), configurable via `BLOOD_CACHE_DIR` and `BLOOD_CACHE_MAX_GB` (default 10 GiB). Never trust a `.blood/` cache folder checked into an untrusted repository—delete it and let Blood rebuild from source.

## Essential CLI Commands

Blood's CLI is designed for both interactive terminal work (with styled output via Scalpel in v0.0.23+) and machine-readable automation (`--json`):

| Command | Purpose |
| :--- | :--- |
| `blood new <name>` | Create a new Blood project |
| `blood test` | Incrementally typecheck and run only affected tests (supports `--seeds`, `--fuzz`, `--replay`, `--trace`) |
| `blood check` | Typecheck, effect-check, and ownership-check the workspace (`blood --json check` for structured output) |
| `blood run [entry]` | Build and run the default or named entry point (e.g., `blood run ui.checklist.main`) |
| `blood build --release` | Compile optimized native binary (`LLVM -O3`; add `--lto=thin` for ThinLTO) |
| `blood lint` | Run static lint checks (`--json` emits `schema_version: 1` findings; configured via `blood-lint.json`) |
| `blood pkg add <name>` | Add a first-party or Git dependency (`blood pkg update`, `blood pkg fetch`) |
| `blood profile <entry>` | Profile instructions, heap allocations, and buffer copies (`--save baseline`, `--compare baseline`, `--asm`, `--static`) |
| `blood rewrite --to <ver>` | Apply official migration rules when upgrading pre-alpha compiler releases |

## Built-In Offline Introspection (`guide`, `map`, `show`)

One of Blood's standout developer-experience features is that the compiler binary embeds offline documentation and exact signature search. You never have to guess a standard library signature:

```bash
# Read embedded language and pitfall guides offline
blood guide ownership
blood guide effects
blood guide concurrency
blood guide traps
blood guide std

# Search exact signatures across std or packages
blood map --sig 'std.text.*'
blood map --sig 'std.*gzip*'

# Inspect full documentation for a specific symbol
blood show --docs std.time.parse_rfc3339
```

> [!TIP]
> **Two-Stage Development Loop:** Blood's official coding-agent skill (`skills/blood/SKILL.md`) recommends running `blood test` during your inner edit loop because it only typechecks what the selected tests reach and skips clean tests. Run `blood check && blood lint && blood build` as your final verification gate.

## Managing Dependencies & Upgrading Releases

Add first-party packages from the Blood repository with `blood pkg add`:

```bash
blood pkg add http
blood pkg add sql
blood pkg add sql.sqlite
```

In `package.blood`, dependencies declare explicit capability grants (for example, `pkg/quic` requires `[.Net, .Clock, .Fs]`, and native FFI packages like `ui.app` require `allow_ffi: true` on their `Dep` line).

Because Blood is pre-alpha, compiler releases ship automated migration rules. For example, upgrading a project from `0.0.23` to `0.0.24` uses `blood rewrite`:

```bash
export BLOOD_TOOLCHAIN=local
blood pkg update
blood rewrite --to 0.0.24 --from 0.0.23           # dry-run preview
blood rewrite --to 0.0.24 --from 0.0.23 --apply --allow-dirty
```

## Editor Support

Official editor integrations live under `editors/` in `anomalyco/blood` and cover **VS Code** (including breakpoint debugging), **Zed**, **Neovim** (LSP docs, indentation, folds, and variant highlighting), and **Sublime Text** (`.tmLanguage` grammar).

## Next Steps

Move on to [Part 2: Language Foundations & Refinement Types](../02-language-foundations/01-values-types-and-control-flow.md) to learn Blood's import-free syntax, types, pattern matching, and `where` refinements.
