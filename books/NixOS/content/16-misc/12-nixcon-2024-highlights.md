# NixCon 2024 highlights

NixCon 2024 marked an inflection point for the Nix and NixOS ecosystem: governance formalized around elected steering structures, nixpkgs adopted structural changes (`pkgs/by-name`) to eliminate central merge bottlenecks, and developer workflows standardized on cached, lockfile-driven shells and multi-implementation conformance. Those 2024 decisions established the baseline used across 2025–2026 production setups.

## Governance and multi-implementation conformance

Following community governance reforms in 2024, NixOS and Nixpkgs moved toward clearer separation between Foundation infrastructure stewardship and technical steering (the NixOS Steering Committee and Nixpkgs maintainer teams). At the same time, the emergence of **Lix** and **Tvix/Snix** alongside upstream **Nix (CppNix)** shifted the ecosystem from treating a single C++ binary as the implicit specification to writing explicit conformance tests for evaluator semantics, store protocols, and CLI behavior.

For teams maintaining internal NixOS modules, this had an immediate practical consequence: relying on undocumented evaluator quirks or deprecated `nix-env` state became a liability. Writing strict, typed NixOS modules and pinning flake inputs with explicit lockfiles ensures portability across Nix and Lix clients alike. See [ecosystem map](../08-internals/07-ecosystem-map.md) and [Nix implementations conformance](../08-internals/01b-nix-implementations-conformance.md).

## Nixpkgs `pkgs/by-name` architecture

Historically, adding a package to Nixpkgs required editing `pkgs/top-level/all-packages.nix`—a file exceeding 40,000 lines that generated constant Git merge conflicts and slowed CI evaluation.

In 2024, Nixpkgs standardized on `pkgs/by-name/`, an auto-discovered directory sharded by the first two characters of the package name:

```text
pkgs/by-name/
  ri/
    ripgrep/
      package.nix
  fd/
    fd/
      package.nix
```

Any directory matching `pkgs/by-name/<two-letter-prefix>/<attr-name>/package.nix` is automatically imported with `pkgs.callPackage` without touching `all-packages.nix`.

### Authoring a `by-name` package

```nix
# pkgs/by-name/ex/example-cli/package.nix
{
  lib,
  rustPlatform,
  fetchFromGitHub,
}:

rustPlatform.buildRustPackage rec {
  pname = "example-cli";
  version = "1.2.0";

  src = fetchFromGitHub {
    owner = "example";
    repo = "example-cli";
    rev = "v${version}";
    hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
  };

  cargoHash = "sha256-BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=";

  meta = {
    description = "Example CLI packaged with pkgs/by-name conventions";
    homepage = "https://github.com/example/example-cli";
    license = lib.licenses.mit;
    mainProgram = "example-cli";
  };
}
```

Key conventions enforced by `nixpkgs-vet` and CI checks:

- **No `with lib;` at the top of files**: Reference `lib.licenses.mit`, `lib.makeBinPath`, and `lib.optionalString` explicitly so scope stays readable and static analysis tools can trace every symbol.
- **SRI hashes only**: Use `hash = "sha256-..."` (Subresource Integrity base64 format) instead of legacy `sha256 = "0abc..."` nix-base32 strings.
- **Explicit `meta.mainProgram`**: Enables `nix run nixpkgs#example-cli` and `lib.getExe pkgs.example-cli` without hardcoding binary names.

## Flake lockfile hygiene and `follows` deduplication

Large multi-flake repositories frequently suffer from **input explosion**: if a project depends on 10 community flakes and each brings its own pinned `nixpkgs` and `flake-utils` in `flake.lock`, evaluating `nix flake check` or `nixos-rebuild` instantiates `nixpkgs` multiple times in memory and downloads redundant closures.

Deduplicate shared inputs explicitly with `.follows`:

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    flake-parts.url = "github:hercules-ci/flake-parts";

    home-manager = {
      url = "github:nix-community/home-manager/release-25.11";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    sops-nix = {
      url = "github:Mic92/sops-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };
}
```

Inspect a `flake.lock` for duplicate `nixpkgs` nodes with:

```bash
jq '.nodes | to_entries[] | select(.value.original.repo? == "nixpkgs") | {key, rev: .value.locked.rev}' flake.lock
```

### Alternatives to flakes: `npins` and `lon`

Not every production team adopted flakes. For projects that prioritize pure `nix-build` / `niv`-style pinning without experimental flags or Git-tree copying overhead, `npins` (storing pins in `npins/sources.json`) emerged as the lightweight standard in 2024–2025:

```bash
npins init
npins add github NixOS nixpkgs --branch nixos-25.11
```

## Developer shells and `nix-direnv` caching

Running `nix develop` interactively on every directory change re-evaluates `flake.nix` (often taking 2–10 seconds). Pairing `direnv` with `nix-direnv` caches the evaluated shell environment and creates persistent GC roots inside `.direnv/`, making subsequent `cd` transitions instantaneous (<50 ms) and protecting shell dependencies from `nix-collect-garbage`.

Enable it declaratively in NixOS or Home Manager:

```nix
{
  programs.direnv = {
    enable = true;
    nix-direnv.enable = true;
  };
}
```

## Failure modes

- **`flake.lock` `follows` mismatches breaking downstream builds**: Pointing an input's `nixpkgs.follows` to a much newer or older `nixpkgs` branch than the upstream flake tests against can trigger removed-attribute errors (for example, renamed Python packages or `stdenv` API changes). Pin release branches together (such as `nixos-25.11` with `home-manager/release-25.11`).
- **`pkgs/by-name` sharding validation failures**: Placing `my-tool/package.nix` under `pkgs/by-name/my/` with an attribute name that does not match the directory name, or importing private helper files inside `pkgs/by-name` directly, fails `nixpkgs` CI checks. Keep internal helpers in `pkgs/by-name/my/my-tool/` and reference them relatively (`./helper.nix`).
- **Stale `.direnv` GC roots consuming disk space**: Because `nix-direnv` pins every `devShell` dependency under `.direnv/flake-profile-*`, abandoned project directories accumulate gigabytes of uncollectable `/nix/store` paths. Periodically clean old project `.direnv` directories before running `nix-collect-garbage -d`.
- **Uncommitted files invisible to flakes**: Flakes only evaluate files tracked by Git (`git add`). Creating a new `.nix` module without staging it produces `error: path '/nix/store/.../new-module.nix' does not exist`, even though the file is visible on disk.
