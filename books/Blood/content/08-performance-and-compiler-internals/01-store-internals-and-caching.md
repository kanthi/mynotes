# Compiler Store Internals & Cache Architecture

Blood's compiler (`compiler/`) and standard library (`std/`) are **self-hosted**—written in Blood itself—and verified in CI with a 3-stage bootstrap (`B2 == B3` byte-identical stage verification) targeting macOS arm64, Linux x86-64 (`x86-64-v3`: AVX2/BMI2), Linux arm64, Windows x86-64 (experimental), and `wasm32`.

## Definition-Addressed Incremental Queries

Instead of recompiling whole files or crates on every edit, Blood syncs `.blood` source files into a query-based definition store that tracks two independent cryptographic hashes per symbol:

1. **Signature hash (`SIG_HASH_DOMAIN`):** Covers the item's name, visibility, parameter modes (`mut`/`move`), types, `needs { ... }`, and `fails { ... }`.
2. **Body hash:** Covers the implementation inside `{ ... }`.

When you change only a function body, its signature hash stays identical—so every caller's type check, ownership check, and effect check remains valid in the store. Only the edited body and tests in its **reach graph** are re-evaluated.

## External Cache Layout (v0.0.23+)

Starting in v0.0.23, Blood moved workspace stores out of `<repo>/.blood/` into a shared user cache directory so repositories stay clean and caches can be managed centrally:

```text
~/.cache/blood/                 # (%LOCALAPPDATA%\blood\cache on Windows; override via BLOOD_CACHE_DIR)
├── v1/ws/<key>/f36/            # workspace definition stores (selectable via --slot)
├── v1/pkgs/                    # locked downloaded dependencies & Git checkouts
├── objs/                       # compiled object files & ThinLTO artifacts
└── k2-std/                     # precompiled standard library store
```

### Managing Cache Size & CI Persistence

| Environment Variable / Flag | Purpose |
| :--- | :--- |
| `BLOOD_CACHE_DIR` | Move the Blood cache to a custom directory (also the directory to cache in CI) |
| `BLOOD_CACHE_MAX_GB` | Auto-prune cap for `objs/`, `k2-std/`, and `v1/pkgs/` (default `10` GiB; set `0`, `off`, or `none` to disable) |
| `--slot <name>` | Isolate parallel workspace store slots |
| `--frozen` | Enforce `--locked` + `--offline` while keeping caching enabled (v0.0.24+) |
| `--read-only-store` | Prevent any writes to the definition store |

> [!WARNING]
> **Security Boundary:** Never trust or reuse a `.blood/` cache committed inside an untrusted repository, and never pass `BLOOD_DB` inside a checkout. In v0.0.23+, cache opens refuse symlinks and use exclusive `memo.tmp` creation to prevent local symlink attacks.

## Next Steps

Learn how to lock down hot-path latency and allocations with `@budget` and `blood profile` in [Profiling, `@budget` Gates & Hot-Path Optimization](02-profiling-budgets-and-optimization.md).
