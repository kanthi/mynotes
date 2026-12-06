---
title: Reproducibility (honest view)
---

# Reproducibility (honest view)

Nix guarantees **build isolation** through input-addressed store paths and sandboxing, not automatic bit-for-bit reproducibility. Running the same derivation twice in a sandboxed Nix store prevents undeclared dependencies from leaking in, yet two builds of the same `.drv` can still emit different bytes if the compiler embeds timestamps, random seeds, unsorted filesystem listings, or host CPU instructions.

## Input-addressed vs bit-for-bit reproducibility

Every standard Nix derivation is **input-addressed**: its output path `/nix/store/<hash>-<name>` is computed from the cryptographic hash of the `.drv` file (inputs, build script, environment variables, system), *before* the build runs.

Inside the Linux sandbox (`sandbox = true`), Nix enforces strict isolation:

- Network access is disabled (except for Fixed-Output Derivations).
- Only explicitly declared `buildInputs` and `nativeBuildInputs` are bind-mounted into `/nix/store`.
- `HOME` is set to `/homeless-shelter`, `TZ` is `UTC`, and `SOURCE_DATE_EPOCH` defaults to `315532800` (`1980-01-01T00:00:00Z`).
- `UID` and `GID` are mapped inside a user namespace.

However, the Linux kernel, CPU instruction set, and wall-clock/filesystem state inside the build directory remain visible to the build process. If a build tool records `uname -r`, `/proc/cpuinfo`, or `readdir()` order, the output bytes will differ between two runs even though the `/nix/store/<hash>` path is identical.

## Detecting non-determinism

Use `nix build --rebuild` to verify whether a derivation produces identical output bytes when built a second time:

```bash
# Build initially (or fetch from cache), then rebuild and compare byte-for-byte
nix build nixpkgs#hello
nix build --rebuild --keep-failed nixpkgs#hello
```

If the second build differs from the existing store path, Nix aborts with an error and leaves the differing output in `/nix/store/<hash>-hello.check` (when `--keep-failed` is passed). Inspect the exact binary or archive differences with `diffoscope`:

```bash
nix run nixpkgs#diffoscope -- \
  /nix/store/<hash>-hello \
  /nix/store/<hash>-hello.check
```

> [!TIP]
> The upstream NixOS reproducibility tracker (`reproducible.nixos.org` / `r13y.com`) continuously rebuilds NixOS minimal ISO closures to measure bit-for-bit reproducibility across releases. When packaging critical infrastructure software, add `--rebuild` checks to your CI pipeline on a dedicated verification job.

## Common sources of non-reproducibility and fixes

Most non-determinism in Nix builds comes from five predictable sources:

| Source | Symptom | Fix |
| :--- | :--- | :--- |
| **Timestamps** | Embedded `__DATE__`, `.pyc` mtimes, `gzip` headers, `ar` headers | Respect `SOURCE_DATE_EPOCH`, pass `gzip -n`, `tar --sort=name --mtime=@$SOURCE_DATE_EPOCH` |
| **Directory order** | Unsorted `readdir()` in Python, CMake, or custom scripts | Sort file lists explicitly (`LC_ALL=C sort`, `sorted()` in Python) |
| **Parallelism races** | Generated headers or unity builds vary with `-j$NIX_BUILD_CORES` | Fix upstream Makefile dependencies or set `enableParallelBuilding = false;` |
| **Host CPU probing** | `-march=native`, `cpuid` flags baked into binaries (OpenBLAS, FFTW) | Disable native tuning flags (`-Dcpu_baseline=...`), target generic baseline ISA |
| **Randomness / UUIDs** | Random temp paths, ASLR-sensitive PGO, random build IDs | Seed PRNGs deterministically, strip build IDs or pass `--build-id=sha1` |

### Fixed-Output Derivations (FODs) and upstream tarballs

Fetchers like `fetchurl`, `fetchFromGitHub`, and `fetchCargoVendor` are Fixed-Output Derivations: they are allowed network access because Nix verifies their output against a declared `hash` (SRI format `sha256-...`). See [02-fetchers-fod.md](02-fetchers-fod.md) for fetcher mechanics.

FODs introduce two practical reproducibility traps:

1. **Upstream archive regeneration**: Git hosting forges (including GitHub) occasionally change `gzip` compression levels or `git archive` metadata on `/archive/<tag>.tar.gz` URLs, breaking existing `fetchFromGitHub` hashes even though the source tree is unchanged. Prefer `fetchFromGitHub` with `forceFetchGit = true` or `fetchgit` when archiving stability matters, because Git tree hashes are content-addressed.
2. **Impure vendoring**: Language ecosystems that mutate lockfiles or fetch unpinned transitive dependencies during FOD generation must pin exact lockfile revisions (`cargoLock.lockFile`, `npmDepsHash`).

## Content-addressed derivations (RFC 62)

In standard input-addressed Nix, adding a whitespace comment to a C header changes the `.drv` hash and forces every downstream package to rebuild, even if the compiled `.so` is byte-identical.

**Content-addressed derivations** (`experimental-features = ca-derivations`) compute the output store path from the hash of the *output contents* after the build finishes (using a floating placeholder during the build and rewriting references afterward). This enables **early cutoff**: if a rebuilt library produces the exact same binary hash, downstream dependents skip rebuilding entirely.

> [!WARNING]
> As of 2025-2026, `ca-derivations` remains an experimental feature. `cache.nixos.org` serves input-addressed store paths, and enabling `ca-derivations` globally changes how store paths are addressed and signed, making your builds incompatible with standard binary caches unless you run your own CA-aware cache.

## Honest threat model and supply-chain limits

Treating Nix as a complete supply-chain guarantee without inspecting its boundaries leads to false confidence:

- **Bootstrap seeds**: Every Nixpkgs `stdenv` roots back to pre-built binary bootstrap tarballs (`bootstrap-tools`) for each architecture. Reproducibility starts *after* the bootstrap seed unless you perform a full source-based bootstrap (such as `live-bootstrap`).
- **Sandbox escapes**: Derivations setting `__noChroot = true` (rare, mostly proprietary installers or impure tests) or builds run with `sandbox = false` can read host state and break isolation. Audit `__noChroot` usage in any security-sensitive closure.
- **Unverified `.drv` inputs**: Nix proves that a build came from a specific `.drv`, not that the upstream tarball inside the FOD is free of backdoors. Combine Nix hashes with upstream signature verification and provenance checks covered in [18-security-backporting-and-supply-chain-provenance.md](18-security-backporting-and-supply-chain-provenance.md).

## Reproducible images for non-Nix operating systems

Nix can provide a pinned build environment even when the resulting image is intended for Ubuntu or another distribution. Reproducibility applies to the declared build steps and inputs; it does not automatically make a vendor base image trustworthy or identical across mutable tags. Pin the base image by digest, record customization steps as derivations, and test the final image with the target runtime and update process. This approach is useful when software builds need Nix's dependency control but production must remain on a different operating system. Example: [building Ubuntu images with Nix](https://linus.schreibt.jetzt/posts/ubuntu-images.html).
