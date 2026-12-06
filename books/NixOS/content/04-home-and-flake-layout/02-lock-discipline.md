---
title: Lock file discipline
---

# Lock file discipline

A `flake.nix` without a committed `flake.lock` is only a template; `flake.lock` is what turns symbolic branch references like `github:NixOS/nixpkgs/nixos-25.11` into exact, content-addressed Git revisions and NAR hashes. Treating `flake.lock` as an artifact you blindly regenerate on every rebuild introduces silent toolchain drift, redundant `nixpkgs` evaluations, and cache misses across your fleet.

## Anatomy of flake.lock

`flake.lock` is a JSON graph (schema version 7) mapping each input node to its `original` URL, its `locked` immutable state (`rev`, `narHash`, `lastModified`), and its transitive `inputs`:

```json
{
  "nodes": {
    "home-manager": {
      "inputs": {
        "nixpkgs": [
          "nixpkgs"
        ]
      },
      "locked": {
        "lastModified": 1764001200,
        "narHash": "sha256-...",
        "owner": "nix-community",
        "repo": "home-manager",
        "rev": "a1b2c3d4e5f6...",
        "type": "github"
      }
    }
  }
}
```

Inspect the current lock state without parsing JSON manually:

```bash
nix flake metadata
```

This prints every resolved input, its exact revision, and the timestamp of the last commit.

## Deduplicating inputs with follows

Every third-party flake (`home-manager`, `disko`, `sops-nix`, `nix-flatpak`, `impermanence`) declares its own `inputs.nixpkgs`. Without deduplication, Nix fetches and evaluates a separate copy of `nixpkgs` for each input, inflating memory usage during `nixos-rebuild` and occasionally causing subtle ABI mismatches between host and module packages.

Use `inputs.<name>.inputs.nixpkgs.follows` to force every compatible input onto your primary `nixpkgs` pin:

```nix
# flake.nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    nixpkgs-unstable.url = "github:NixOS/nixpkgs/nixos-unstable";

    home-manager = {
      url = "github:nix-community/home-manager/release-25.11";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    sops-nix = {
      url = "github:Mic92/sops-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };
}
```

> [!WARNING]
> Only use `follows` on inputs that target the same release cadence or explicitly support arbitrary `nixpkgs` versions. Forcing `home-manager/master` to follow `nixpkgs/nixos-25.11` (or `home-manager/release-25.11` to follow `nixos-unstable`) frequently breaks evaluation when module options or package names diverge across releases.

## Selective updates vs full updates

Avoid running bare `nix flake update` right before an urgent host change; updating every input at once mixes unrelated kernel, compiler, and third-party module bumps into a single diff. Update only the input you intend to advance:

```bash
# Update a single input (Nix 2.19+ syntax)
nix flake update nixpkgs-unstable

# Update multiple specific inputs together
nix flake update nixpkgs home-manager

# Temporarily test a local checkout of an input without editing flake.nix
nixos-rebuild build --flake .#workstation --override-input sops-nix path:/home/alice/src/sops-nix
```

> [!NOTE]
> The older `nix flake lock --update-input <name>` flag was deprecated in Nix 2.19 in favor of `nix flake update <name>`. Use `nix flake lock --override-input` only when you intentionally want to write a temporary override into `flake.lock`.

## Dual-channel pinning for workstations

Production servers should track a stable NixOS release (`nixos-25.11`), while workstations often need newer editors, CLI tools, or GPU drivers from `nixos-unstable`. Expose `pkgs-unstable` cleanly via `specialArgs` or an overlay rather than mixing unstable NixOS system modules:

```nix
# Inside flake.nix outputs
let
  pkgsUnstableFor = system: import inputs.nixpkgs-unstable {
    inherit system;
    config.allowUnfree = true;
  };
in
{
  nixosConfigurations.workstation = nixpkgs.lib.nixosSystem {
    specialArgs = {
      inherit inputs;
      pkgsUnstable = pkgsUnstableFor "x86_64-linux";
    };
    modules = [ ./hosts/workstation ];
  };
}
```

This keeps the kernel, systemd, and NixOS modules on the stable release while allowing targeted packages (`pkgsUnstable.neovim`, `pkgsUnstable.ruff`) to track unstable.

## Fleet lock hygiene and diffing

Before committing a `flake.lock` update, inspect what actually changed in the built closure rather than guessing from commit hashes:

```bash
# Build the new system closure without switching
nixos-rebuild build --flake .#edge-01

# Compare the running system against the newly built result
nix store diff-closures /run/current-system ./result
```

`nix store diff-closures` (or `nvd diff /run/current-system ./result`) lists exact package version bumps and closure size deltas, catching unexpected kernel, OpenSSL, or glibc rebuilds before rollout.

## Failure modes

| Failure mode | Cause | Fix |
| :--- | :--- | :--- |
| Evaluation OOM on low-RAM VPS | Un-deduplicated `nixpkgs` inputs evaluated 4–5 times | Add `inputs.nixpkgs.follows = "nixpkgs"` to all compatible inputs |
| `home-manager` module evaluation error after update | `nixpkgs` and `home-manager` branches out of sync | Match release branches (e.g., `nixos-25.11` with `release-25.11`) |
| Cache miss on every rebuild | Tracking `github:NixOS/nixpkgs/master` instead of `nixos-25.11` or `nixos-unstable` | Pin branches built by Hydra (`nixos-*`) so binary cache hits `cache.nixos.org` |
| Unreproducible local builds | `--override-input` committed accidentally or dirty git tree | Inspect `git diff flake.lock` before committing; run `nix flake check` |

Next, wire per-user environments into this locked flake using [Home Manager on NixOS](03-home-manager.md).

## Flakes: a pinned interface, not a complete reproducibility guarantee

A flake exposes named outputs such as `packages`, `devShells`, `nixosConfigurations`, and `checks`; its lock file records the revisions of declared inputs. This makes dependencies and configuration entry points easier to review and share, provided the flake files are tracked by Git (Nix ignores untracked files in a Git-backed flake source). A lock file pins inputs, but builds can still depend on platform, impure evaluation, network access in non-fixed-output steps, or undeclared environmental assumptions. Review input changes deliberately and check the outputs you actually consume. Further reading: [flake concepts](https://ebzzry.com/en/flakes/), [practical flake structure](https://serokell.io/blog/practical-nix-flakes), and [a practitioner's notes on flakes](https://jvns.ca/blog/2023/11/11/notes-on-nix-flakes/).

## Use `follows` only when shared revisions are compatible

An input's `follows` entry reuses another input's revision, which can shrink a large flake graph and reduce duplicate evaluation or builds. It also overrides the revision that a dependency declared for itself. Use it when the dependency is known to work with the root flake's version; otherwise preserve the dependency's own pin. Treat every `follows` as a compatibility decision and validate the combined graph after updates, rather than adding it mechanically to silence duplicate-input warnings. Reference: [automatic flake input follows](https://fzakaria.com/2024/07/31/automatic-nix-flake-follows.html).
