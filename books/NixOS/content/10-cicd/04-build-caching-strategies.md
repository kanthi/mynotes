---
title: Build Caching Strategies
---

# Build Caching Strategies

A binary cache only speeds up builds when the derivation hashes requested by CI and target hosts actually match what was cached. If a single-line edit to `README.md` changes the input hash of your entire application, or if two flake inputs evaluate different revisions of `nixpkgs`, cache hit rates collapse and every pipeline falls back to compiling from scratch.

## Narrowing source closures with `lib.fileset`

By default, passing `src = ./.` to `mkDerivation` hashes the entire repository directory into `/nix/store`. Any change to documentation, CI workflows, or unrelated hosts alters the `src` store path, invalidating every downstream build.

Use `nixpkgs.lib.fileset` to declare the exact files a derivation depends on:

```nix
{ lib, stdenv }:
let
  fs = lib.fileset;
  sourceFiles = fs.unions [
    ./src
    ./Cargo.toml
    ./Cargo.lock
  ];
in
stdenv.mkDerivation {
  pname = "my-service";
  version = "1.4.0";

  src = fs.toSource {
    root = ./.;
    fileset = fs.difference sourceFiles (fs.maybeMissing ./src/local-scratch.txt);
  };
}
```

With `fs.toSource`, editing `docs/RUNBOOK.md` or `.github/workflows/ci.yml` produces the exact same `src` hash, resulting in an immediate cache hit.

> [!TIP]
> Avoid `builtins.filterSource` for new derivations. `lib.fileset` composes cleanly with `fs.unions`, `fs.intersection`, and `fs.fileFilter`, and reports clear evaluation errors if a required path does not exist.

## Separating dependency builds from application code

Compiled languages (Rust, Go, TypeScript) spend 80–95% of build time compiling third-party dependencies rather than first-party code. Structure derivations so dependency compilation lives in its own cached derivation:

- **Rust (`crane`)**: `craneLib.buildDepsOnly` builds all crates from `Cargo.lock` into a `target/` artifact cached independently of `src/`. Subsequent code edits only recompile the workspace crate.
- **Go (`buildGoModule`)**: `vendorHash` creates a fixed-output derivation (FOD) for `go mod download`; `go build` still runs on source changes, but Go's module fetch is cached across all versions with the same `go.sum`.
- **Node.js (`buildNpmPackage` / `pnpm`)**: `npmDepsHash` / `fetchPnpmDeps` isolates `node_modules` tarballs into a separate FOD.
- **Python (`uv2nix`)**: Each wheel in `uv.lock` is built as an independent Nix derivation, so changing one dependency or your application module never rebuilds NumPy or PyTorch.

Example two-stage Rust build with `crane`:

```nix
{ craneLib, lib }:
let
  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [
      ./Cargo.toml
      ./Cargo.lock
      ./src
    ];
  };

  commonArgs = {
    inherit src;
    strictDeps = true;
  };

  # Stage 1: Cached as long as Cargo.lock and toolchain do not change
  cargoArtifacts = craneLib.buildDepsOnly commonArgs;
in
# Stage 2: Rebuilds only first-party crates when ./src changes
craneLib.buildPackage (commonArgs // {
  inherit cargoArtifacts;
})
```

## Eliminating duplicate `nixpkgs` evaluations

Every `inputs.<name>` in `flake.nix` that brings its own `nixpkgs` lock entry forces Nix to evaluate a separate copy of `nixpkgs` and potentially build duplicate toolchains and libraries. Pin secondary inputs to your primary `nixpkgs` using `.follows`:

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";

    home-manager = {
      url = "github:nix-community/home-manager/release-25.11";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    sops-nix = {
      url = "github:Mic92/sops-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    deploy-rs = {
      url = "github:serokell/deploy-rs";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };
}
```

Inspect `flake.lock` to verify no unintended `nixpkgs_2` or `nixpkgs_3` nodes remain:

```bash
jq '.nodes | keys | map(select(startswith("nixpkgs")))' flake.lock
```

> [!WARNING]
> Some specialized flakes (such as `nix-darwin` or bleeding-edge Rust overlays) occasionally break if forced onto an older `nixpkgs` via `follows`. Only override `inputs.nixpkgs.follows` when the upstream input targets a compatible release branch, and verify with `nix flake check`.

## Multi-tier cache hierarchy

Design your caching topology as three tiers ordered by latency and trust:

```text
Tier 1: Local / Runner Store (0 ms)
  └── Persistent NixOS runner or GitHub Magic Nix Cache (ephemeral, fast)
        │ miss
        ▼
Tier 2: Team Binary Cache — Attic / Harmonia / S3 (5–30 ms)
  └── Organization-signed closures, custom packages, crane deps, NixOS toplevels
        │ miss
        ▼
Tier 3: Upstream Cache — cache.nixos.org (20–100 ms)
  └── Standard nixpkgs derivations and base toolchains
```

Configure `substituters` in priority order so local/team caches are queried before `cache.nixos.org` only when they are faster, or let `cache.nixos.org` serve standard packages while your team cache serves custom derivations (default `Priority: 40` on both, or `Priority: 30` on an on-LAN Harmonia instance).

## Diagnosing unexpected cache misses

When CI rebuilds a derivation you expected to be cached, compare the derivation inputs rather than guessing:

```bash
# 1. Inspect the exact derivation path Nix wants to build
nix path-info --derivation .#nixosConfigurations.edge-01.config.system.build.toplevel

# 2. Diff two derivations to see which input hash changed
nix derivation show /nix/store/<old>.drv > old.json
nix derivation show /nix/store/<new>.drv > new.json
diff -u old.json new.json | head -n 60

# 3. Check why a runtime closure unexpectedly depends on a large build tool
nix why-depends ./result /nix/store/<unexpected-pkg>
```

Using `nix-diff` (available in `nixpkgs#nix-diff`) provides a colorized, recursive diff of two `.drv` files, immediately pinpointing whether a `src` hash, an environment variable, or a transitive `nixpkgs` bump caused the rebuild.

## Common failure modes

| Failure mode | Cause | Resolution |
| :--- | :--- | :--- |
| **Every PR rebuilds the world** | `src = ./.` includes `README.md` or `.github/`, or `flake.nix` uses impure `builtins.currentTime` | Switch to `lib.fileset.toSource` and remove impure evaluation calls |
| **Duplicate `glibc` / `gcc` in closure** | Secondary flake inputs did not set `inputs.nixpkgs.follows = "nixpkgs"` | Add `.follows` in `flake.nix` and run `nix flake lock` |
| **IFD breaks parallel evaluation** | Import From Derivation (`builtins.readFile` on a built path) forces sequential builds during eval | Replace IFD with pure Nix lockfile parsers (`crane`, `uv2nix`, `buildGoModule`) |
| **Bloat in `/nix/store` cache** | Build-time inputs (`-dev` headers, compilers) leaked into runtime closure | Check `nix why-depends` and move build tools to `nativeBuildInputs` |

Next, integrate automated `nixosTest` suites and lints into your CI stages in [Testing in CI Pipelines](05-testing-in-ci-pipelines.md).

## Persist cache state in CI

Nix CI jobs benefit from both a persistent local store and a trusted remote binary cache. A GitHub Actions cache can restore prior store paths, while a substituter such as Cachix or a hosted cache can share outputs across runners and developers. Configure signing keys and trusted substituters deliberately; a cache is part of the software supply chain, so consumers should accept only caches they intend to trust. Monitor hit rates and avoid uploading every transient output when storage and egress costs outweigh rebuild time. The [Magic Nix Cache action](https://determinate.systems/posts/magic-nix-cache/) is one example of integrating cache behavior into GitHub Actions; [Cachix runners](https://www.cachix.org/github-runners-for-nix-nixos) describe persistent-store runners.
