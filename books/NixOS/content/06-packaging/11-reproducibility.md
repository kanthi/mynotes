---
title: Reproducibility (honest view)
---

# Reproducibility (honest view)

Two builders can agree on the expected output path and still produce different bytes. To diagnose that situation, separate the derivation that describes the build from the files the builder actually wrote.

## Input-addressed vs bit-for-bit reproducibility

For an input-addressed output, Nix can determine its store path before running the builder. The path depends on the derivation and its inputs. A compiler that embeds the current time can produce different results under that same description.

On Linux, a [Nix sandbox](https://nix.dev/manual/nix/stable/command-ref/conf-file.html#conf-sandbox) restricts filesystem access to the build environment, input store paths and configured exceptions. Dependencies include transitive inputs as well as packages named directly in the recipe. Fixed-output builds can use the network. Check the builder configuration and build hooks before assuming a particular timezone, home directory or `SOURCE_DATE_EPOCH`.

Consider two machines that both download the same cached package. Matching bytes establish that they obtained the same artifact. An independent build requires at least one machine to execute the builder again. For that comparison keep the source revision, target system and derivation fixed.

## Detecting non-determinism

Use `nix build --rebuild` to verify whether a derivation produces identical output bytes when built a second time:

```bash
# Build initially (or fetch from cache), then rebuild and compare byte-for-byte
nix build nixpkgs#hello
nix build --rebuild --keep-failed nixpkgs#hello
```

If Nix reports a difference, record the original path and the retained output path printed by the builder. Use the actual paths from that run. For a local build with the original `result` link still in place, set `REBUILT` to the retained path before running this comparison.

```bash
original=$(readlink -f result)
nix run nixpkgs#diffoscope -- "$original" "${REBUILT:?set REBUILT to the retained output path}"
```

A changed manual page and identical binaries suggest a documentation generator or timestamp. A change confined to debug sections suggests embedded build paths. Rebuild after changing one suspected input and record whether the difference moves.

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
