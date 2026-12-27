# Releases, Roadmap & Migration Guide

Blood is under rapid pre-alpha development at [blood-lang.org](https://blood-lang.org/) and [github.com/anomalyco/blood](https://github.com/anomalyco/blood) (MIT license). Because the language explicitly does **not** guarantee backward compatibility before `1.0`, knowing what changed across recent releases—and how to run `blood rewrite`—keeps your workspaces moving smoothly.

## Release Timeline (`v0.0.19` – `v0.0.24`)

The December 2026 release train focused on tightening ownership diagnostics, stabilizing machine-readable tooling for editors and AI agents, refining the shared build store, and polishing standard library ergonomics (see the official [changelog](https://blood-lang.org/changelog) and [GitHub releases](https://github.com/anomalyco/blood/releases)).

| Release | Notable Highlights |
| --- | --- |
| **`v0.0.24`** *(Dec 27, 2026)* | Latest release. Added `std.text.into_bytes`, refined `blood rewrite` migration passes, and continued store, diagnostic, and standard library improvements. |
| **`v0.0.23`** | Tightened inout/mutability checking with `invalid_inout_argument` (rejecting `mut` on non-place temporary expressions); expanded structured JSON output (`blood lint --json` with `schema_version: 1`) and cache store flags (`--slot`, `--frozen`, `--read-only-store`, `BLOOD_CACHE_DIR`, `BLOOD_CACHE_MAX_GB`). |
| **`v0.0.19` – `v0.0.22`** | Iterative improvements to the store-backed compiler pipeline, `view` / `from { ... }` checking, deterministic test layers, `pkg/verify` model checking, `@derive` macros, and WebAssembly (`--target wasm32`) code size. |

## Automated Upgrades with `blood rewrite`

Instead of hand-editing breaking syntax or stdlib renames across every file after upgrading your `blood` binary, use the built-in codemod tool:

```bash
# Preview or apply an automated migration from v0.0.23 to v0.0.24
blood rewrite --to 0.0.24 --from 0.0.23 --apply --allow-dirty

# Run a single targeted rewrite pass
blood rewrite --pass <pass-name>
```

### Recommended Upgrade Workflow

1. **Commit or snapshot** your working tree before upgrading so `git diff` shows every rewrite cleanly.
2. **Upgrade the toolchain** and check `blood --version`.
3. **Run `blood rewrite`** with `--from` and `--to` matching your previous and target versions.
4. **Verify with `blood check` and `blood test`** (or `blood --json check` in CI).
5. **Audit `invalid_inout_argument` sites**: If you previously passed a temporary expression to a `mut` parameter, bind it to a local `let` variable first.

## Pre-Alpha Caveats & Production Readiness

Before adopting Blood for production workloads, keep three official caveats in mind:

- **No pre-1.0 stability guarantee**: Syntax, standard library paths, and IR/cache formats may change between `0.0.x` releases. Pin your toolchain version in CI and use `--frozen` for reproducible builds.
- **Ownership checker gaps**: The ownership and `view` checker still has known edge-case gaps under active hardening; pair `blood check` with `@budget`, property tests, and `pkg/verify` specs.
- **Unaudited cryptography and TLS**: The bundled cryptographic and TLS modules—including `std.crypto`, BLAKE3 in `std.hash`, `pkg/bls`, `pkg/jwt`, `pkg/kzg`, `pkg/merkle`, `pkg/secp256k1`, `pkg/tls`, and `pkg/http/tls`—have **not** undergone an independent security audit. Do not rely on them for high-assurance production security without external review or an audited boundary proxy.

## Official Resources

- **Official Website**: [blood-lang.org](https://blood-lang.org/)
- **Changelog**: [blood-lang.org/changelog](https://blood-lang.org/changelog)
- **Source Repository**: [github.com/anomalyco/blood](https://github.com/anomalyco/blood)
- **Releases**: [github.com/anomalyco/blood/releases](https://github.com/anomalyco/blood/releases)
- **Package & Ecosystem Directory**: [blood.so](https://blood.so/)
