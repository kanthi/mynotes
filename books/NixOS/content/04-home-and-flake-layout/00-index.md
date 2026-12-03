---
title: Home Manager and flake layout
---

# Home Manager and flake layout

Scaling a NixOS configuration from a single machine to a fleet of laptops, workstations, and servers requires separating hardware declarations, shared system profiles, per-user environments, and pinned dependency locks. A well-structured flake repository keeps `flake.nix` thin, enforces deterministic lockfile updates, and integrates Home Manager cleanly with XDG standards and per-project development shells.

## Chapters in this part

| Chapter | Scope |
| :--- | :--- |
| [Flake repository layout](01-flake-layout.md) | Separating `hosts/`, `modules/`, and `homes/` with clean dependency direction |
| [Lock file discipline](02-lock-discipline.md) | Input pinning, `follows` deduplication, selective updates, and fleet lock hygiene |
| [Home Manager on NixOS](03-home-manager.md) | NixOS module integration vs standalone, `useGlobalPkgs`, and atomic user generations |
| [Home files and XDG](04-hm-files-xdg.md) | `home.file`, `xdg.configFile`, `pkgs.formats`, and handling mutable app configs |
| [Shell and editor configuration](04b-shell-and-editor-configuration.md) | Declarative Zsh/Fish, Neovim, tmux, and terminal tooling in Home Manager |
| [Home Manager services](05-hm-services.md) | User-level `systemd` units, `gpg-agent`, `ssh-agent`, and background daemons |
| [direnv and devShell](06-direnv-devshell.md) | Per-repository `nix develop` environments activated automatically via `nix-direnv` |
| [Multi-language dev environments](06b-multi-language-dev-environments.md) | Composing Python, Go, Rust, and Node toolchains in reproducible `devShells` |
| [Migrating Docker Desktop to devShells](06c-migrating-docker-desktop-to-devshells.md) | Replacing heavyweight local container workflows with native Nix devshells and services |
| [flake-parts](07-flake-parts.md) | Modularizing large `flake.nix` outputs across `perSystem` and `flake` modules |
| [Flake checks and CI gates](08-flake-checks.md) | Wiring `nix flake check`, NixOS VM tests, and formatting gates into CI |
| [Lightweight overlays](09-overlays-light.md) | Pinning, patching, and overriding packages without polluting global `nixpkgs` |
| [Determinate Nix, WASM, and flake schemas](10-determinate-wasm-and-flake-schemas.md) | Typed flake outputs, Determinate Nix features, and modern evaluation extensions |
| [Multi-arch flake template](11-multi-arch-flake-template.md) | Building and checking `x86_64-linux` and `aarch64-linux` targets from one flake |

## Architectural decisions

1. **Choose NixOS-integrated Home Manager by default** on NixOS hosts (`useGlobalPkgs = true`, `useUserPackages = true`) so user dotfiles and system services roll back together in a single `nixos-rebuild switch` generation. Use standalone `home-manager` only for non-NixOS Linux or macOS machines.
2. **Adopt `flake-parts` when `flake.nix` exceeds ~120 lines** or when you maintain multiple architectures (`x86_64-linux`, `aarch64-linux`), custom packages, and `devShells` alongside `nixosConfigurations`.
3. **Keep `flake.lock` strict** using `follows` on `nixpkgs` across all inputs (`home-manager`, `disko`, `sops-nix`, `nix-flatpak`) so every host evaluates a single consistent package set.
