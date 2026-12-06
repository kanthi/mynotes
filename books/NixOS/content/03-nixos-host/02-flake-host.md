---
title: Flake-defined hosts
---

# Flake-defined hosts

A flake-defined NixOS host replaces implicit channel state (`NIX_PATH`, `/root/.nix-defexpr`) with an explicit, content-locked dependency graph in `flake.nix` and `flake.lock`. Every evaluation of `nixosConfigurations.<hostname>` resolves the exact same `nixpkgs` revision, third-party modules, and system architecture regardless of which machine runs the evaluator.

## Anatomy of `flake.nix` for a NixOS host

`nixpkgs.lib.nixosSystem` is the entry point that evaluates a list of NixOS modules into a system closure (`config.system.build.toplevel`). In a minimal single-host repository, `flake.nix` declares inputs, outputs, and the host's module list:

```nix
{
  description = "Production NixOS host configuration";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
    # Unstable channel for selectively pulling newer packages without upgrading the whole OS
    nixpkgs-unstable.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs = { self, nixpkgs, nixpkgs-unstable, ... }@inputs:
    let
      system = "x86_64-linux";
      # Pass unstable pkgs cleanly via specialArgs without mutating global nixpkgs
      unstablePkgs = import nixpkgs-unstable {
        inherit system;
        config.allowUnfree = false;
      };
    in
    {
      nixosConfigurations.edge-01 = nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs = {
          inherit inputs unstablePkgs;
        };
        modules = [
          ./hosts/edge-01/configuration.nix
          ./hosts/edge-01/hardware-configuration.nix
        ];
      };
    };
}
```

> [!NOTE]
> `system` passed directly to `nixpkgs.lib.nixosSystem` sets `pkgs.stdenv.hostPlatform.system` in `nixpkgs` 24.11 and earlier, and remains supported, though setting `nixpkgs.hostPlatform = "x86_64-linux";` inside the host's module configuration is preferred in 2025–2026 because it keeps architecture ownership inside the module system rather than the top-level flake glue.

### `specialArgs` vs `_module.args`

Both `specialArgs` and `_module.args` inject extra arguments into NixOS modules, but they operate at different phases of module evaluation:

| Mechanism | Evaluation Phase | Safe for `imports`? | Risk of Infinite Recursion |
| :--- | :--- | :--- | :--- |
| `specialArgs` | Before module fixed-point | Yes | Low (evaluated outside `config`) |
| `_module.args` | Inside module fixed-point | No | High if referenced in `imports` |

Use `specialArgs` for `inputs`, flake-level helpers, or pre-instantiated package sets such as `unstablePkgs`. Never pass `config`-derived values through `specialArgs`, and never use `_module.args` for anything needed inside an `imports = [ ... ];` list—doing so triggers `infinite recursion encountered` during `nixos-rebuild`.

## Host directory layout and `hardware-configuration.nix`

Separating hardware discovery from policy keeps host definitions portable across VMs, bare metal, and cloud instances:

```text
.
├── flake.nix
├── flake.lock
├── hosts/
│   └── edge-01/
│       ├── configuration.nix
│       └── hardware-configuration.nix
└── modules/
    └── base.nix
```

`nixos-generate-config` writes `hardware-configuration.nix` during [host installation](01-install.md). Commit it to Git, and inspect it before trusting it in production:

```nix
# hosts/edge-01/hardware-configuration.nix
{ config, lib, pkgs, modulesPath, ... }:

{
  imports = [
    (modulesPath + "/installer/scan/not-detected.nix")
  ];

  boot.initrd.availableKernelModules = [ "nvme" "xhci_hpd" "ahci" "usb_storage" "sd_mod" ];
  boot.initrd.kernelModules = [ ];
  boot.kernelModules = [ "kvm-amd" ];
  boot.extraModulePackages = [ ];

  fileSystems."/" = {
    device = "/dev/disk/by-uuid/7c4f2e1a-9b3d-4a21-8e1c-1234567890ab";
    fsType = "ext4";
  };

  fileSystems."/boot" = {
    device = "/dev/disk/by-uuid/ABCD-1234";
    fsType = "vfat";
    options = [ "fmask=0077" "dmask=0077" ];
  };

  swapDevices = [ ];

  nixpkgs.hostPlatform = lib.mkDefault "x86_64-linux";
  hardware.cpu.amd.updateMicrocode = lib.mkDefault config.hardware.enableRedistributableFirmware;
}
```

> [!WARNING]
> Do not re-run `nixos-generate-config` blindly on an existing host without `--no-filesystems` or reviewing the diff. If you later adopt `disko` or custom ZFS/Btrfs mount options, `nixos-generate-config` will overwrite carefully tuned `fileSystems` attributes with raw UUID mounts.

## Pure evaluation and Git staging

Flakes enforce pure evaluation: Nix copies the repository into `/nix/store` before evaluating `flake.nix`. When the directory is a Git repository, Nix only copies files **tracked by Git** (staged or committed). Untracked files do not exist from the evaluator's perspective.

```bash
# Stage a newly created host file before evaluating
git add hosts/edge-01/configuration.nix

# Verify the flake evaluates cleanly without building the full closure
nix flake check --no-build
nix eval .#nixosConfigurations.edge-01.config.system.stateVersion
```

If you forget `git add`, `nixos-rebuild` fails with a misleading `path '/nix/store/...-source/hosts/edge-01/configuration.nix' does not exist` error even though `ls` shows the file on disk.

> [!TIP]
> You do not need to `git commit` while iterating locally—`git add` (including `git add -N` for intent-to-add) makes a file visible to the flake evaluator. Commit once `nixos-rebuild build` or `nix flake check` passes.

## Locking, updating, and pinning inputs

`flake.lock` records the exact Git commit hash, NAR hash, and timestamp of every input. Never edit `flake.lock` by hand. Use `nix flake update` selectively so upgrades remain auditable:

```bash
# Update a single input (e.g., only unstable packages, leaving nixos-25.05 untouched)
nix flake update nixpkgs-unstable

# Update all inputs and inspect what changed
nix flake update
git diff flake.lock
```

When multiple third-party flakes (such as `home-manager`, `sops-nix`, or `disko`) each declare their own `nixpkgs` input, evaluation pulls multiple copies of `nixpkgs` into `/nix/store` and increases memory usage. Deduplicate them with `.follows`:

```nix
inputs = {
  nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
  disko = {
    url = "github:nix-community/disko";
    inputs.nixpkgs.follows = "nixpkgs";
  };
};
```

For multi-host repositories, see [flake layout](../04-home-and-flake-layout/01-flake-layout.md) and [lock discipline](../04-home-and-flake-layout/02-lock-discipline.md).

## Eliminating `/etc/nixos` drift

Once a host is managed from a Git-backed flake (for example `/srv/nixos-config` or `~/infra/nixos`), `/etc/nixos/configuration.nix` becomes stale legacy state. Either remove `/etc/nixos/configuration.nix` or replace `/etc/nixos` with a symlink—or point `nixos-rebuild` explicitly at the repository:

```bash
sudo nixos-rebuild switch --flake /srv/nixos-config#edge-01
```

If the system's `networking.hostName` matches the attribute name under `nixosConfigurations`, `--flake /srv/nixos-config` resolves `#$(hostname)` automatically. Explicitly specifying `#edge-01` is safer in automation and remote deployments because it prevents accidental deployment to the wrong host if `networking.hostName` has not been set yet.

## Failure modes and diagnostics

- **Untracked file error (`does not exist` inside `/nix/store/...-source`)**: Caused by creating a `.nix` file in a Git repo without running `git add`. Fix with `git add <file>` and re-run evaluation.
- **Channel fallback or `NIX_PATH` mismatch**: If `nixos-rebuild` runs without `--flake` and `/etc/nixos/flake.nix` does not exist, it falls back to legacy channels (`nix-channel`). Guard against this by deleting `/etc/nixos/configuration.nix` and setting `nix.channel.enable = false;` in the host config.
- **Input divergence (`follows` mismatch)**: Pinning a third-party flake's `nixpkgs` to an older release branch via `.follows` can break modules that rely on newer `lib` functions. If `nix flake check` fails inside a third-party module after adding `.follows`, check that module's supported NixOS release branch.
- **Unfree package evaluation failure**: Evaluating with `nixpkgs.config.allowUnfree = true;` inside a host module does not affect separate `import nixpkgs-unstable` calls in `flake.nix`. Configure `allowUnfree` (or `allowUnfreePredicate`) explicitly in both places if needed.

## Organize a growing host configuration

Split a host configuration along stable responsibilities such as hardware, users, networking, secrets, and services. Keep each machine's entry point small and import reusable modules rather than copying a large monolithic file. Home Manager can share user-level settings, while NixOS modules define privileged host services. Put secrets in a separate encrypted workflow and make the flake's host inventory easy to audit. This structure keeps a workstation and a server consistent where they should be while allowing their roles to differ. Reference: [organizing system configurations](https://johns.codes/blog/organizing-system-configs-with-nixos).

Additional references: [Anatomy of a NixOS configuration](https://unmovedcentre.com/technology/2024/02/24/anatomy-of-a-nixos-config.html), [Converting an existing NixOS install to flakes](https://drakerossman.com/blog/how-to-convert-default-nixos-to-nixos-with-flakes).
