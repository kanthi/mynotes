---
title: Flakes and project devShells
---

# Flakes and project devShells

Flakes enforce hermetic, reproducible evaluation by replacing ambient `NIX_PATH` channels and system-dependent impurities with an explicit `flake.nix` manifest and a cryptographic `flake.lock` file. Every external dependency—`nixpkgs`, overlays, or third-party modules—is pinned to an exact Git revision and NAR hash.

## Anatomy of `flake.nix` and `flake.lock`

A `flake.nix` exports an attribute set containing `description`, `inputs`, and an `outputs` function:

```nix
{
  description = "Go service with pinned toolchain and devShell";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
  };

  outputs = { self, nixpkgs }:
    let
      supportedSystems = [ "x86_64-linux" "aarch64-linux" "aarch64-darwin" "x86_64-darwin" ];
      forAllSystems = nixpkgs.lib.genAttrs supportedSystems;
    in
    {
      packages = forAllSystems (system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        {
          default = pkgs.buildGoModule {
            pname = "api-server";
            version = "0.1.0";
            src = ./.;
            vendorHash = pkgs.lib.fakeHash;
          };
        }
      );

      devShells = forAllSystems (system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        {
          default = pkgs.mkShellNoCC {
            packages = with pkgs; [ go gopls golangci-lint jq ];
            env = {
              CGO_ENABLED = "0";
            };
          };
        }
      );

      formatter = forAllSystems (system: nixpkgs.legacyPackages.${system}.nixfmt-rfc-style);
    };
}
```

Using `nixpkgs.lib.genAttrs` avoids external utility dependencies (`flake-utils`) while supporting Linux and macOS hosts cleanly.

### Managing `flake.lock`

- **Initial lock**: Running any flake command (`nix flake check`, `nix develop`) generates `flake.lock`. Commit `flake.lock` to Git.
- **Full update**: `nix flake update` advances all inputs to their latest upstream commits.
- **Targeted update**: `nix flake update nixpkgs` updates only `nixpkgs`, leaving other pinned inputs untouched.
- **Input deduplication (`follows`)**: When multiple inputs depend on `nixpkgs`, pin them to your primary input so evaluation does not instantiate duplicate `nixpkgs` trees:

```nix
inputs = {
  nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
  home-manager = {
    url = "github:nix-community/home-manager/release-25.11";
    inputs.nixpkgs.follows = "nixpkgs";
  };
};
```

## Pure evaluation rules

During flake evaluation, Nix enforces strict purity:

- `builtins.currentSystem` is undefined (system architecture must come from explicit keys like `packages.x86_64-linux`).
- Files outside the flake root cannot be read via arbitrary filesystem paths.
- Inside a Git repository, **only Git-tracked files** (staged or committed) are copied into the flake store input. Untracked files do not exist to the evaluator.

> [!TIP]
> When creating a new `.nix` file in a flake repo, run `git add -N path/to/file.nix` immediately so Nix sees it without requiring a full commit.

## Standard flake output schema

| Output Attribute | Expected Structure | Consumed By |
| :--- | :--- | :--- |
| `packages.<system>.<name>` | Derivation | `nix build .#<name>`, `nix run` |
| `devShells.<system>.<name>` | `mkShell` derivation | `nix develop .#<name>` |
| `apps.<system>.<name>` | `{ type = "app"; program = "..."; }` | `nix run .#<name>` |
| `checks.<system>.<name>` | Derivation (tests/linters) | `nix flake check` |
| `formatter.<system>` | Derivation (formatter binary) | `nix fmt` |
| `nixosConfigurations.<host>` | `lib.nixosSystem { ... }` | `nixos-rebuild --flake .#<host>` |
| `overlays.default` | `final: prev: { ... }` | Downstream flakes and `nixpkgs.overlays` |

## Production `devShells` and `direnv`

`pkgs.mkShell` (or `pkgs.mkShellNoCC` when no C/C++ compiler is required) constructs a non-buildable environment derivation specifically for `nix develop`:

- **`packages`**: Runtime and developer tools added to `PATH`.
- **`env`**: Declarative environment variables exported cleanly without shell quoting bugs.
- **`inputsFrom`**: Inherits `nativeBuildInputs` and `buildInputs` from your project's package derivation automatically so CI builds and local shells never drift.
- **`shellHook`**: Shell commands executed on entry (keep minimal and idempotent).

### Instant activation with `nix-direnv`

Running `nix develop` manually on every terminal tab is slow and drops your shell customization. Pair `direnv` with `nix-direnv` so entering a project directory activates the `devShell` automatically and caches the evaluation as a GC root:

```bash
# .envrc (commit to repository; run `direnv allow` once locally)
use flake
```

`nix-direnv` caches the evaluated shell environment in `.direnv/` (add `.direnv/` to `.gitignore`), making subsequent directory entries instantaneous even offline.

## Failure modes

- **Input explosion in `flake.lock`**: Omitting `inputs.<dep>.inputs.nixpkgs.follows = "nixpkgs"` causes five flakes to pull five separate copies of `nixpkgs`, multiplying evaluation RAM and download bandwidth. Audit `nix flake metadata` regularly.
- **Using `--impure` in CI**: Passing `--impure` to work around missing inputs or `builtins.currentSystem` defeats hermeticity and hides host-dependent failures. Fix the `flake.nix` inputs or pass explicit `--override-input` flags instead.
- **Uncommitted `flake.lock` or dirty tree confusion**: Nix prints `warning: Git tree '...' is dirty` whenever tracked files have uncommitted edits; if a build depends on `self.rev`, dirty trees only expose `self.dirtyRev` (`self.rev` becomes unavailable).

## Related chapters

- [Modern Nix CLI](07-modern-cli.md)
- [Laziness, imports, and lib](05-laziness-imports-lib.md)
- [Classic CLI literacy](09-classic-cli-literacy.md)
