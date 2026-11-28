---
title: "Hybrid fleets with Clan and nix-darwin"
---

# Hybrid fleets with Clan and nix-darwin

**Goal:** Manage a mixed fleet of **NixOS servers/edge nodes** and **Apple Silicon macOS workstations** from a single flake—using **Clan** for declarative fleet inventory, automatic per-host secret generation (`vars`), and peer-to-peer mesh networking, alongside **`nix-darwin`** for macOS system configuration.

> [!NOTE]
> If your fleet consists solely of homogeneous Linux servers in one data center, [Colmena](04-colmena.md) or [deploy-rs](03-deploy-rs.md) may be all you need. Reach for **Clan + `nix-darwin`** when you want **zero-manual-key-copying secret generation**, **built-in P2P mesh VPNs**, and **first-class macOS laptops** sharing one repository.

![Unified Flake with Clan inventory, vars secret generation, peer-to-peer mesh VPN, and nix-darwin managing NixOS servers and macOS workstations](../../images/diagram-clan-darwin-hybrid-fleet.svg)

## Why hybrid fleets need a unifying layer

Most real engineering teams do not run NixOS everywhere:

- **Servers, routers, and edge boxes** run **NixOS 26.05** (`x86_64-linux` and `aarch64-linux`), provisioned over SSH with `nixos-anywhere` and Disko.
- **Developer laptops** frequently run **macOS on Apple Silicon** (`aarch64-darwin`), managed declaratively via **`nix-darwin`** and Home Manager.

> [!IMPORTANT]
> **Platform pin note (26.05):** As documented in [Current Nix and NixOS](../16-misc/01-current-nix-and-nixos.md), NixOS **26.05** is the final release supporting `x86_64-darwin`; that target is dropped in 26.11. Standardize all new Darwin fleet definitions on **`aarch64-darwin`**.

Managing these two worlds separately leads to copy-pasted SSH keys, drifting binary cache trust, and ad-hoc Tailscale or WireGuard configs. **Clan** (`clan-core`) bridges the gap by treating the fleet as a graph of **machines**, **roles**, **generated secrets (`vars`)**, and **mesh networks**, while `nix-darwin` exposes a NixOS-like module system for macOS.

## Clan architecture: inventory, vars, and mesh networking

Clan organizes a fleet around four concepts that eliminate common Colmena/sops-nix boilerplate:

| Component | What it replaces or wraps | Why it matters for hybrid fleets |
|-----------|---------------------------|----------------------------------|
| **`clan.inventory`** | Hand-wired `imports` across `nixosConfigurations` | Assigns machines to **roles** (e.g., `peer`, `controller`, `backup-server`, `backup-client`) in one JSON/Nix structure |
| **`clan.vars`** | Manual `sops` YAML editing and `ssh-to-age` bootstrapping | Runs pure/impure **generators** once (e.g., WireGuard private/public keys, Borg passphrases, host SSH keys), encrypts private outputs with `age`/`sops` per recipient, and exposes **public facts** to peer machines automatically |
| **Mesh VPN modules** | Hand-configured WireGuard endpoint tables | Built-in modules for **WireGuard**, **Mycelium**, or **ZeroTier** exchange public keys and endpoints via `vars` so laptops and NAT-ed edge nodes reach each other directly |
| **`clan` CLI** | Wrapping `nixos-anywhere`, `disko`, `nixos-facter`, and `nixos-rebuild` | `clan machines install` bootstraps bare metal from Disko + hardware facter reports; `clan machines update` pushes updates over SSH or the mesh |

### How `clan.vars` eliminates secret chicken-and-egg problems

In traditional [sops-nix](../05-services-and-security/02-sops-nix.md) setups, adding a VPN peer or backup target requires generating keys on your laptop, encrypting them into `secrets/*.yaml`, extracting the public key, and pasting it into another host's module. With `clan.vars`, a service module declares a **generator**:

- **Secret outputs** (`secret = true`) are encrypted with the target machine's `age` key and admin keys, stored under `vars/per-machine/<host>/...` in Git, and deployed to `/run/secrets/...` on activation.
- **Shared or public outputs** (`secret = false`, such as a WireGuard public key or SSH host pubkey) are stored in plaintext in `vars/` so every other machine in the inventory can read `config.clan.core.vars.generators.<name>.files.<file>.value` at evaluation time.

## Integrating `nix-darwin` for macOS workstations

`nix-darwin` evaluates `darwinConfigurations.<host>` using the same Nix module system (`options`, `config`, `lib.mkIf`, `lib.mkDefault`) that powers NixOS—mapped onto macOS primitives instead of `systemd`:

| Concern | NixOS (`nixosConfigurations`) | macOS (`darwinConfigurations`) | Shareable in common module? |
|---------|-------------------------------|--------------------------------|-----------------------------|
| **Init / services** | `systemd.services.*` | `launchd.daemons.*` / `launchd.user.agents.*` | No — guard with `pkgs.stdenv.isLinux` / `isDarwin` or split modules |
| **Nix daemon** | `nix.settings.*`, `nix.gc` | `nix.settings.*`, `nix.optimise` (or external Determinate daemon) | **Yes** — share `substituters`, `trusted-public-keys`, `experimental-features` |
| **User environment** | `home-manager.nixosModules.home-manager` | `home-manager.darwinModules.home-manager` | **Yes** — share `homes/*.nix` profiles (shell, git, editor, direnv) |
| **GUI apps & OS prefs** | Wayland/XDG modules + `nix-flatpak` | `homebrew.casks`, `homebrew.brews`, `system.defaults` | No — Darwin-only module |
| **Activation command** | `sudo nixos-rebuild switch --flake .#<host>` | `sudo darwin-rebuild switch --flake .#<host>` | Different CLI entrypoints |

### Sharing modules cleanly without evaluation errors

Never import a module containing `boot.loader.*` or `systemd.*` into `darwinConfigurations`, or `homebrew.*` into `nixosConfigurations`. Split your flake modules into three tiers:

1. **`modules/common/`**: `nix.settings` (binary caches, `trusted-users`, flakes), `nixpkgs.config`, shared SSH public keys, and `home-manager` imports.
2. **`modules/nixos/`**: Linux kernel, Disko, `systemd`, firewall (`nftables`), Clan server services.
3. **`modules/darwin/`**: `nix-darwin` `system.defaults`, Touch ID for `sudo` (`security.pam.services.sudo_local.touchIdAuth = true`), `homebrew` declarative taps/casks, and Darwin-specific Nix daemon notes.

## Worked example: unified hybrid fleet flake

The following `flake.nix` illustrates a clean hybrid repository combining **Clan** (for `core-01` and `backup-01` NixOS hosts with an encrypted mesh and automated Borg backups) and **`nix-darwin`** (for `mbp-alice` on `aarch64-darwin`) sharing one nixpkgs pin and common Nix/Home Manager configuration:

```nix
# flake.nix
{
  description = "Hybrid NixOS + nix-darwin fleet managed with Clan";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

    clan-core = {
      url = "https://git.clan.lol/clan/clan-core/archive/main.tar.gz";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    nix-darwin = {
      url = "github:LnL7/nix-darwin/nix-darwin-26.05";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    home-manager = {
      url = "github:nix-community/home-manager/release-26.05";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = inputs@{ self, nixpkgs, clan-core, nix-darwin, home-manager, ... }:
    let
      clan = clan-core.lib.clan {
        inherit self;
        meta.name = "hyb-fleet";

        # Declarative fleet inventory: roles, tags, and mesh services
        inventory = {
          machines = {
            core-01 = {
              tags = [ "server" "mesh" ];
              deploy.targetHost = "root@core-01.mesh.internal";
            };
            backup-01 = {
              tags = [ "backup" "mesh" ];
              deploy.targetHost = "root@backup-01.mesh.internal";
            };
          };

          instances = {
            # Peer-to-peer encrypted mesh across tagged NixOS hosts
            mycelium-mesh = {
              module.name = "mycelium";
              roles.peer.tags.mesh = { };
            };

            # Automated encrypted Borg backups with generated vars keys
            fleet-backup = {
              module.name = "borgbackup";
              roles.client.tags.server = { };
              roles.server.tags.backup = { };
            };

            # Fleet-wide admin SSH keys & shared binary cache trust
            admin-access = {
              module.name = "admin";
              roles.default.tags.all = { };
            };
          };
        };

        machines = {
          core-01 = ./machines/core-01/configuration.nix;
          backup-01 = ./machines/backup-01/configuration.nix;
        };
      };
    in
    {
      # Export Clan's generated nixosConfigurations and clanInternals
      inherit (clan.config) nixosConfigurations clanInternals;

      # Export Apple Silicon macOS workstations via nix-darwin
      darwinConfigurations.mbp-alice = nix-darwin.lib.darwinSystem {
        system = "aarch64-darwin";
        specialArgs = { inherit inputs; };
        modules = [
          ./modules/common/nix-settings.nix
          ./machines/mbp-alice/configuration.nix
          home-manager.darwinModules.home-manager
          {
            home-manager.useGlobalPkgs = true;
            home-manager.useUserPackages = true;
            home-manager.users.alice = import ./homes/alice/darwin.nix;
          }
        ];
      };
    };
}
```

And a clean `modules/common/nix-settings.nix` shared by both NixOS and `nix-darwin`:

```nix
# modules/common/nix-settings.nix
{ ... }:
{
  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    substituters = [
      "https://cache.nixos.org"
      "https://cache.fleet.example.invalid"
    ];
    trusted-public-keys = [
      "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
      "cache.fleet.example.invalid-1:REPLACE_WITH_YOUR_KEY="
    ];
  };
}
```

And the macOS workstation definition (`machines/mbp-alice/configuration.nix`):

```nix
# machines/mbp-alice/configuration.nix
{ pkgs, ... }:
{
  networking.hostName = "mbp-alice";
  system.stateVersion = 5;

  # Allow Touch ID for sudo in terminal sessions
  security.pam.services.sudo_local.touchIdAuth = true;

  # Allow macOS workstation to build/push Linux closures to a remote builder
  nix.linux-builder.enable = false; # set true if building x86_64/aarch64-linux locally

  # Declarative macOS GUI casks alongside Nix CLI packages
  homebrew = {
    enable = true;
    onActivation.cleanup = "zap";
    casks = [ "ghostty" "orbstack" ];
  };

  environment.systemPackages = with pkgs; [ git age jq ];
}
```

## Day-2 operations: bootstrapping, secret rotation, and upgrades

### Bootstrapping new NixOS nodes vs. macOS workstations

```bash
# 1. Inspect hardware of a booted NixOS installer ISO and capture facter.json
clan machines init-hardware-config core-01 root@192.0.2.50

# 2. Generate per-machine age/WireGuard/Borg vars locally (encrypted in git)
clan vars generate core-01

# 3. Partition with Disko and install remotely via nixos-anywhere
clan machines install core-01 --target-host root@192.0.2.50

# 4. Subsequent updates over SSH or the encrypted mesh
clan machines update core-01
```

On the macOS workstation (`mbp-alice`):

```bash
# Fresh install: use the Nix 2.36 Rust installer (supports aarch64-darwin multi-user)
curl -sSfL https://channels.nixos.org/nix-latest/nix-installer | sh -s -- install

# First bootstrap and subsequent switches
sudo nix run nix-darwin -- switch --flake .#mbp-alice
sudo darwin-rebuild switch --flake .#mbp-alice
```

> [!TIP]
> **Nix 2.36 on macOS:** If your macOS laptops run upstream Nix, upgrading to **Nix 2.36+** resolves long-standing Darwin `fork()` safety issues in `nix-daemon` via `--stdio` worker spawning, and replaces `lsof`-based GC runtime root scanning with native `libproc`. See [Nix 2.36 and the official installer](../16-misc/13-nix-2-36-release-and-installer.md).

### Rotating generated Clan secrets

When an admin leaves or a host is reprovisioned:

```bash
# Update admin age recipients in clan config, then re-encrypt or regenerate
clan vars keygen --help
clan vars generate --regenerate core-01
clan machines update core-01
```

### Linux builds from macOS laptops

A `nix-darwin` laptop evaluates `nixosConfigurations.core-01`, but cannot natively compile `x86_64-linux` or `aarch64-linux` derivations on macOS without a Linux builder. Configure either:

1. **`nix.buildMachines`** pointing over SSH/mesh to one of your NixOS build hosts (`ssh-ng://builder@core-01.mesh.internal`), or
2. **`nix.linux-builder.enable = true`** in `nix-darwin` for an on-demand local Linux VM builder when offline.

## Pitfalls and when to stay on Colmena or deploy-rs

| Symptom or trap | Root cause | Fix |
|-----------------|------------|-----|
| **`nix-darwin` fails after macOS major upgrade** | macOS overwrites `/etc/zshrc`, `/etc/bashrc`, or `/nix` synthetic firmlink | Re-run installer repair / `darwin-rebuild switch` after OS upgrades |
| **Clan `vars` fails to decrypt on target host** | Machine's SSH/age key changed on reinstall without updating `vars` recipients | Re-encrypt with `clan vars fix` or regenerate per-machine vars before `install` |
| **Darwin build hangs or fails on `systemd.*` options** | NixOS-only module imported in `darwinConfigurations` | Separate `modules/common/` from `modules/nixos/` and `modules/darwin/` |
| **Using `homebrew.onActivation.cleanup = "zap"` unexpectedly** | `"zap"` uninstalls any unmanaged Homebrew formula/cask on the Mac | Start with `"none"` or `"uninstall"` until every team cask is declared |
| **Over-engineering a 3-server Linux-only homelab** | Clan + `nix-darwin` adds framework surface you do not need | Keep [Colmena](04-colmena.md) or [deploy-rs](03-deploy-rs.md) if you have no macOS hosts or mesh needs |

## Checklist

- [ ] `flake.nix` pins `nixos-26.05` and `nix-darwin-26.05` (`aarch64-darwin` for all new Macs)
- [ ] `modules/common/` contains only cross-platform Nix and Home Manager settings
- [ ] `clan.vars` encrypted secrets committed in Git; private keys never stored in plaintext
- [ ] Encrypted mesh connectivity verified between NixOS nodes and admin laptops
- [ ] Remote Linux builder or `nix.linux-builder` tested from `mbp-alice` before emergency deploys

## Sources

- [Clan documentation (`clan.lol`)](https://docs.clan.lol/) — `clan-core`, `inventory`, `vars` generators, mesh modules, and `clan machines`
- [nix-darwin manual & repository](https://github.com/LnL7/nix-darwin) — `darwinConfigurations`, `system.defaults`, `homebrew`, and `nix.linux-builder`
- [Ecosystem map](../08-internals/07-ecosystem-map.md) — evaluating `nix-darwin` against Capstone flake discipline
- [Colmena](04-colmena.md) and [deploy-rs](03-deploy-rs.md) — Linux-only push deployment alternatives
- [Nix 2.36 and the official installer](../16-misc/13-nix-2-36-release-and-installer.md) — macOS `aarch64-darwin` installer and `--stdio` worker fork-safety fix
