# Releases, Roadmap & Migration Guide

Blood is under rapid pre-alpha development at [blood-lang.org](https://blood-lang.org/) and [github.com/anomalyco/blood](https://github.com/anomalyco/blood) (MIT license). Because the language explicitly does **not** guarantee backward compatibility before `1.0`, knowing what changed across recent releases—and how to run `blood update` and `blood rewrite`—keeps your workspaces moving smoothly.

## Release Timeline (`v0.0.19` – `v0.0.25`)

The December 2026 release train focused on tightening ownership diagnostics, stabilizing machine-readable tooling for editors and AI agents, refining the shared build store, and polishing standard library ergonomics (see the official [changelog](https://blood-lang.org/changelog) and [GitHub releases](https://github.com/anomalyco/blood/releases)).

| Release | Notable Highlights |
| :--- | :--- |
| **`v0.0.25`** *(Dec 27, 2026, `427981f`)* | **Latest release.** Targeted patch release cut directly from `v0.0.24` with **no new breaking changes**. Fixed five post-`v0.0.24` regressions: false `view_escapes` on `?` temporaries inside loop bodies (`#8147`), cold-check ownership slowdown via `TypeMemo` reuse (`#8148`), honoring `test_caps` when expanding derives from `test_deps` (`#8143`), ThinLTO cross-module import of cold trap-section globals (`#8352`), and batched layout/header query demands avoiding quadratic `blood check` work (`#8367`), plus an API-diff baseline fix (`#8331`). |
| **`v0.0.24`** *(Dec 27, 2026, `41b020d`)* | Added zero-copy native `std.text.into_bytes`, `blood rewrite --to` with 135 `v0.0.23 -> v0.0.24` migration rules, split `--frozen` from `--read-only-store`, `blood lint --json` (`schema_version: 1` + `findings`), `CACHE_FORMAT` 37, stricter ownership on borrowed handles/read-only slices (`.view_of_mut()`), and capability-bounded external `@derive` helpers. |
| **`v0.0.23`** | Moved default workspace stores to `~/.cache/blood/v1/ws/` (`--slot`, `BLOOD_CACHE_DIR`, `BLOOD_CACHE_MAX_GB`), rejected non-place `mut` arguments (`invalid_inout_argument`), added Scalpel styled CLI output and native `blood rewrite --pass`, raised `OLDEST_CHECKOUT_PIN` to `0.0.23`, and moved HTML builders to `pkg/html`. |
| **`v0.0.19` – `v0.0.22`** | Initial public pre-alpha (`v0.0.19`), `sql.sqlite.Memory` requiring `std.sys.Clock` (`v0.0.20`), Windows x86-64 3-stage bootstrap archives (`v0.0.21`), and cross-package `priv` field enforcement (`sealed_field_read`, `v0.0.22`). |

## Upgrading to `v0.0.25`

### From `v0.0.24`

Because `v0.0.25` introduces **no new breaking changes**, simply upgrade the compiler binary or bump your manifest pin:

```bash
blood update
# or update your workspace/package toolchain pin to 0.0.25
```

### From `v0.0.23`

Update your Blood dependencies first, then run the `v0.0.24` migration rules (add `--allow-dirty` if your checkout has uncommitted changes such as an updated `package.lock`):

```bash
export BLOOD_TOOLCHAIN=local
blood pkg update
blood rewrite --to 0.0.24 --from 0.0.23
blood rewrite --to 0.0.24 --from 0.0.23 --apply --allow-dirty

# Or run a single targeted rewrite pass:
blood rewrite --pass <pass-name>
```

### Recommended Upgrade Workflow

1. **Commit or snapshot** your working tree before upgrading so `git diff` shows every rewrite cleanly.
2. **Upgrade the toolchain** with `blood update` and verify `blood --version`.
3. **Run `blood rewrite`** if crossing a breaking release boundary (such as `v0.0.23 -> v0.0.24/v0.0.25`).
4. **Verify with `blood check` and `blood test`** (or `blood --json check` in CI).
5. **Audit `invalid_inout_argument` sites**: If upgrading from `v0.0.22` or earlier and passing a temporary expression to a `mut` parameter, bind it to a local `let` variable first.

## Pre-Alpha Caveats & Production Readiness

Before adopting Blood for production workloads, keep three official caveats in mind:

- **No pre-1.0 stability guarantee**: Syntax, standard library paths, and IR/cache formats may change between `0.0.x` releases. Pin your toolchain version in CI and use `--frozen` (or `--read-only-store` for read-only caches) for reproducible builds.
- **Ownership checker gaps**: The ownership and `view` checker still has known edge-case gaps under active hardening; pair `blood check` with `@budget`, property tests, and `pkg/verify` specs.
- **Unaudited cryptography and TLS**: The bundled cryptographic and TLS modules—including `std.crypto`, BLAKE3 in `std.hash`, `pkg/bls`, `pkg/jwt`, `pkg/kzg`, `pkg/merkle`, `pkg/secp256k1`, `pkg/tls`, `pkg/tls/io`, and `pkg/http/tls`—have **not** undergone an independent security audit. Terminate TLS in front of Blood with Caddy, nginx, HAProxy, or Cloudflare, or link an audited native library via `ffi`.

## Official Resources

- **Official Website**: [blood-lang.org](https://blood-lang.org/)
- **Changelog**: [blood-lang.org/changelog](https://blood-lang.org/changelog)
- **Source Repository**: [github.com/anomalyco/blood](https://github.com/anomalyco/blood)
- **Releases**: [github.com/anomalyco/blood/releases](https://github.com/anomalyco/blood/releases)
- **Package & Ecosystem Directory**: [blood.so](https://blood.so/)
