---
title: Concepts — Nix language, store, CLI, flakes
---

# Concepts — Nix language, store, CLI, flakes

Nix separates system configuration into two distinct phases: **pure evaluation** of a lazy functional language into build recipes (`.drv` files), and **hermetic realization** of those recipes by `nix-daemon` into immutable, hash-addressed directories under `/nix/store`. Understanding this split—and the data structures that feed it—eliminates guesswork when debugging evaluation errors, bloated closures, or cache misses.

## Architecture of the Nix Stack

Every NixOS host, development shell, or container image is produced by the same pipeline:

```text
  .nix expressions (flakes, modules, pkgs)
        │
        ▼  [nix eval / evaluator] — lazy, pure, produces .drv graph
  /nix/store/<hash>-foo.drv
        │
        ▼  [nix-daemon / builder] — sandboxed, network-isolated (except FODs)
  /nix/store/<hash>-foo/      (immutable outputs + runtime closure)
        │
        ▼  [activation / profiles] — atomic symlink swap
  /run/current-system  ──►  /nix/store/<hash>-nixos-system-...
```

At the base sits `/nix/store`, a flat namespace where every artifact is keyed by a cryptographic hash of its build inputs. Above it sits the Nix language, which exists to construct attribute sets describing derivations and compose them lazily across thousands of packages without evaluating unused branches. At the top sit the modern `nix` CLI and **flakes**, which pin external inputs in `flake.lock` so evaluations produce identical store paths across machines and over time.

## Chapter Map

| Chapter | Core Topic | Primary Artifacts & Commands |
| :--- | :--- | :--- |
| [Why Nix exists](01-why-nix-exists.md) | FHS mutability, diamond dependencies, two-phase eval/realize | `ldd`, `/nix/store`, sandbox guarantees |
| [The Nix store and closures](02-store-and-closures.md) | `nixbase32` hashes, reference scanning, NARs, GC roots | `nix path-info`, `nix why-depends`, `nix store gc` |
| [Nix language: values and attrsets](03-language-attrsets.md) | Primitives, paths vs strings, lists, `let`, `inherit`, `rec`, `//` | `nix eval --expr`, `lib.recursiveUpdate` |
| [Nix language: functions](04-language-functions.md) | Currying, attrset patterns, `callPackage`, `lib.fix`, overlays | `.override`, `.overrideAttrs`, `final: prev:` |
| [Laziness, imports, and lib](05-laziness-imports-lib.md) | Thunk evaluation, `import`, module cycles, `nixpkgs.lib` | `builtins.trace`, `lib.pipe`, `lib.mkIf` |
| [Derivations](06-derivations.md) | `builtins.derivation`, `stdenv.mkDerivation`, FODs, phases | `nix derivation show`, `nix build`, `nix log` |
| [Modern Nix CLI](07-modern-cli.md) | `nix build`, `nix shell`, `nix run`, `nix develop`, `nix eval` | `nix store diff-closures`, `nix search` |
| [Flakes and devShells](08-flakes-devshell.md) | `flake.nix`, `flake.lock`, schema outputs, `mkShell` | `nix flake check`, `nix flake update`, `nix develop` |
| [Classic CLI literacy](09-classic-cli-literacy.md) | Legacy `nix-*` commands encountered in docs and scripts | `nix-shell`, `nix-env`, `nix-collect-garbage`, `nix-store` |

## Verification Environment

The runnable examples in these chapters assume Nix 2.24+ (or compatible implementations such as Lix or Determinate Nix 3.x) with the unified CLI and flakes enabled in `/etc/nix/nix.conf` or `~/.config/nix/nix.conf`:

```text
experimental-features = nix-command flakes
```

To verify your local evaluator and store daemon before running examples:

```bash
nix --version
nix eval --expr '1 + 1'
nix store ping
```

> [!NOTE]
> `nix eval --expr` runs purely in the evaluator and does not require `nix-daemon` or network access. Commands that realize store paths (`nix build`, `nix develop`, `nix shell`) require `nix-daemon` in multi-user installations.

## Where Concepts Connect Next

Once you can read Nix expressions, trace closures, and operate flakes, move to [Nix on Linux](../02-nix-on-linux/00-index.md) to deploy Nix alongside an existing distribution (Fedora, Ubuntu, Debian) via Home Manager and `devShells`, or jump directly to [NixOS Host](../03-nixos-host/00-index.md) to manage an entire Linux system declaratively.
