---
title: Command Cheat Sheet
---

# Command Cheat Sheet

Quick-reference commands for the unified `nix` CLI, `nixos-rebuild`, store diagnostics, binary caching, and VM testing on NixOS.

## Flakes, Packages, and Development Shells

| Task | Command | Notes |
| :--- | :--- | :--- |
| **Initialize flake from template** | `nix flake init -t templates#full` | Creates `flake.nix` in current directory |
| **Validate flake & run checks** | `nix flake check` | Evaluates outputs and runs `checks.<system>` |
| **Update all flake inputs** | `nix flake update` | Rewrites `flake.lock` |
| **Update a single flake input** | `nix flake update nixpkgs` | Pins only `nixpkgs` without touching other inputs |
| **Enter project devShell** | `nix develop` | Opens shell with `devShells.<system>.default` |
| **Run a command in devShell** | `nix develop -c pytest` | Non-interactive execution for scripts/CI |
| **Run a package without installing** | `nix run nixpkgs#jq -- --version` | Downloads/builds and executes binary directly |
| **Temporary shell with tools** | `nix shell nixpkgs#ripgrep nixpkgs#fd` | Adds packages to `$PATH` in a subshell |
| **Build default package** | `nix build` | Creates `./result` GC-root symlink |
| **Build without `./result` link** | `nix build --no-link --print-out-paths` | Prints `/nix/store/...` path for scripting |
| **Search `nixpkgs`** | `nix search nixpkgs ripgrep` | Queries package names and descriptions |

> [!NOTE]
> Uncommitted files in a Git-backed flake are invisible to pure evaluation. Stage new files with `git add <file>` before running `nix build` or `nixos-rebuild`.

## NixOS System Lifecycle and Rollbacks

```bash
# Build and activate a flake-based host configuration
sudo nixos-rebuild switch --flake .#my-host

# Test configuration live without adding a bootloader entry
sudo nixos-rebuild test --flake .#my-host

# Build and register boot entry without activating until next reboot
sudo nixos-rebuild boot --flake .#my-host

# Deploy to a remote host over SSH (building locally or on target)
nixos-rebuild switch --flake .#edge-01 --target-host admin@edge-01.internal --sudo

# Roll back immediately to the previous generation
sudo nixos-rebuild switch --rollback

# List all system generations
sudo nix-env --list-generations -p /nix/var/nix/profiles/system

# Dry-run build to preview which derivations will be built vs fetched
nixos-rebuild dry-build --flake .#my-host
```

## Store Inspection, Debugging, and Garbage Collection

```bash
# Inspect runtime closure size of a built system or package
nix path-info -Sh ./result

# Show why a package depends on another store path
nix why-depends /run/current-system nixpkgs#python3

# Diff two NixOS generations or store closures
nix store diff-closures /nix/var/nix/profiles/system-41-link /nix/var/nix/profiles/system-42-link

# Print failed build logs
nix log /nix/store/<hash>-<name>.drv

# Open an interactive REPL with flake inputs and NixOS config loaded
nix repl --expr 'builtins.getFlake (toString ./.)'

# Delete generations older than 14 days and collect unreferenced store paths
sudo nix-collect-garbage --delete-older-than 14d

# Hardlink identical files in /nix/store to reclaim disk space
sudo nix-store --optimise

# Verify store integrity and repair corrupted paths from substituters
sudo nix-store --verify --check-contents --repair
```

> [!WARNING]
> `nix-collect-garbage -d` deletes **all** old generations, including rollback targets. Prefer `--delete-older-than 14d` or `nix.gc.options` so recent known-good generations remain bootable.

## Binary Caches, Signing, and Remote Builds

```bash
# Generate a binary cache keypair
nix-store --generate-binary-cache-key cache.internal.example cache-priv.key cache-pub.key

# Sign a store path and its closure offline
nix store sign --key-file cache-priv.key --recursive ./result

# Push a closure to an S3 or SSH binary cache
nix copy --to "ssh-ng://nix-builder@cache.internal.example" ./result

# Push a closure to an Attic binary cache
attic push prod:monorepo ./result

# Verify signatures on a store path
nix store verify --trusted-public-keys "cache.internal.example:..." ./result

# Bypass negative narinfo cache when a CI push just completed
nix build --option narinfo-cache-negative-ttl 0 .#my-package
```

## VM Testing and Image Building

```bash
# Build and launch a QEMU VM from a NixOS flake configuration
nixos-rebuild build-vm --flake .#workstation
./result/bin/run-workstation-vm

# Build a bootable ISO or disk image using nixos-generators / nixosConfigurations
nix build .#nixosConfigurations.installer-iso.config.system.build.isoImage

# Run an interactive NixOS integration test VM
nix build .#checks.x86_64-linux.my-integration-test.driverInteractive
./result/bin/nixos-test-driver --interactive

# Provision a bare-metal host remotely with nixos-anywhere
nix run github:nix-community/nixos-anywhere -- --flake .#baremetal-01 root@192.0.2.10
```
