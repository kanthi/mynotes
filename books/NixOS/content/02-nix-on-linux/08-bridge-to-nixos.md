---
title: Bridge to NixOS
---

# Bridge to NixOS

Moving from Nix on Fedora to NixOS does not require throwing away your configuration or relearning package management. Your `flake.nix`, `flake.lock`, `devShell`s, and Home Manager modules carry over directly; NixOS simply extends the exact same Nix evaluation and `/nix/store` model from `$HOME` and project shells to the kernel, bootloader, `/etc`, and system services.

## Fedora + Nix to NixOS translation map

Every operational layer you managed with `dnf` and `systemd` on Fedora has a declarative counterpart in NixOS:

| Layer | Fedora + Nix | NixOS |
|-------|--------------|-------|
| System packages | `sudo dnf install <pkg>` | `environment.systemPackages = [ pkgs.<pkg> ];` |
| System services | `systemctl enable --now sshd` + `/etc/ssh/sshd_config` | `services.openssh.enable = true;` |
| Hostname & network | `hostnamectl` / `nmcli` | `networking.hostName`, `networking.networkmanager.enable = true;` |
| Firewall | `firewall-cmd --add-service=...` | `networking.firewall.allowedTCPPorts = [ ... ];` |
| Users & groups | `useradd`, `usermod -aG wheel` | `users.users.<name> = { isNormalUser = true; extraGroups = [ "wheel" ]; };` |
| Nix daemon config | `/etc/nix/nix.conf` | `nix.settings.*` inside NixOS configuration |
| User environment | Standalone `home-manager switch --flake .#user@host` | `home-manager.nixosModules.home-manager` (applied during `nixos-rebuild`) |
| OS upgrades & rollbacks | `dnf upgrade` / OSTree deployments | `nix flake update` + `nixos-rebuild switch --flake .#<host>` |

## What transfers unchanged vs what changes

### Transfers 1:1

- **`flake.lock` and `nixpkgs` pins**: The same `github:NixOS/nixpkgs/nixos-26.05` input powers both your Fedora Home Manager setup and your NixOS `nixosConfigurations`.
- **Project `devShell`s and `direnv`**: Every project `flake.nix` works identically on NixOS without modification.
- **Home Manager modules**: Your `home.nix` (packages, `programs.git`, `programs.bash`, `xdg.configFile`, `systemd.user.services`) transfers directly.

### What changes on NixOS

1. **No FHS (`/usr/bin`, `/lib64`)**: NixOS only provides `/bin/sh` and `/usr/bin/env`. Scripts with `#!/bin/bash` or `#!/usr/bin/python3` fail unless rewritten to `#!/usr/bin/env bash` or packaged as a Nix derivation (which runs `patchShebangs`).
2. **Prebuilt foreign binaries need `nix-ld`**: Downloaded third-party binaries (vendor CLI installers, VS Code Server, Mason LSP binaries) expect `/lib64/ld-linux-x86-64.so.2`. On NixOS, enable `programs.nix-ld.enable = true;` so those binaries find a dynamic linker and base libraries cleanly.
3. **Drop `targets.genericLinux.enable`**: On NixOS, XDG paths and session variables are wired by the OS itself; remove `targets.genericLinux.enable = true;` when importing `home.nix` into a NixOS host.
4. **Atomic system generations**: `nixos-rebuild switch` updates `/run/current-system` and writes a new bootloader entry in `/boot`. If a kernel or service change breaks boot, you select the previous generation at the boot menu.

## Structuring a unified multi-host flake

You can keep your Fedora workstation (`homeConfigurations`) and your first NixOS host (`nixosConfigurations`) in the same Git repository, sharing common Home Manager modules:

```text
nix-config/
├── flake.nix
├── flake.lock
├── hosts/
│   └── lab-vm/
│       ├── configuration.nix
│       └── hardware-configuration.nix
└── home/
    ├── common.nix          # Shared CLI tools, git, shell, editor
    ├── fedora-ws.nix       # Imports common.nix + targets.genericLinux.enable = true
    └── nixos-lab.nix       # Imports common.nix (no genericLinux)
```

Example `flake.nix` supporting both hosts simultaneously:

```nix
{
  description = "Shared Fedora Home Manager and NixOS host configuration";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

    home-manager = {
      url = "github:nix-community/home-manager/release-26.05";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    { nixpkgs, home-manager, ... }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
    in
    {
      # Existing Fedora daily driver
      homeConfigurations."alice@fedora-ws" = home-manager.lib.homeManagerConfiguration {
        inherit pkgs;
        modules = [ ./home/fedora-ws.nix ];
      };

      # Target NixOS host
      nixosConfigurations.lab-vm = nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [
          ./hosts/lab-vm/configuration.nix
          home-manager.nixosModules.home-manager
          {
            home-manager.useGlobalPkgs = true;
            home-manager.useUserPackages = true;
            home-manager.users.alice = import ./home/nixos-lab.nix;
          }
        ];
      };
    };
}
```

## Pre-flight test: boot your NixOS host in a VM from Fedora

Before wiping hardware or provisioning a server, build and boot your `nixosConfigurations.lab-vm` directly on Fedora using `nix run` (or `nixos-rebuild build-vm` if available). First ensure `hosts/lab-vm/configuration.nix` includes minimal VM-compatible settings (or use `virtualisation.vmVariant` for testing):

```bash
# Build the QEMU VM runner directly from your flake on Fedora
nix build .#nixosConfigurations.lab-vm.config.system.build.vm

# Launch the ephemeral VM (press Ctrl-A X in serial console or close window to exit)
./result/bin/run-lab-vm-vm
```

> [!TIP]
> `system.build.vm` compiles your exact NixOS configuration—including `home-manager` user profiles, systemd services, and firewall rules—into a bootable QEMU image without partitioning any disk. Remove `./result` and any generated `lab-vm.qcow2` file when finished so you do not leave temporary GC roots behind.

## Pre-migration inventory checklist

Run these commands on your Fedora machine before installing NixOS on it so nothing critical is forgotten:

```bash
# 1. List explicitly installed Fedora packages to map to NixOS or Home Manager
dnf repoquery --userinstalled

# 2. Capture custom /etc files and systemd overrides
sudo find /etc/systemd/system -maxdepth 2 -type f
sudo ls -la /etc/NetworkManager/system-connections/

# 3. Record storage layout, UUIDs, and LUKS/Btrfs subvolumes
lsblk -f
findmnt --real
```

## Failure modes during migration

| Failure | Cause | Fix |
|---------|-------|-----|
| `targets.genericLinux.enable` conflicts or warnings on NixOS | Importing Fedora-specific `home.nix` unmodified into NixOS | Split shared config into `home/common.nix`; keep `targets.genericLinux` only in `home/fedora-ws.nix` |
| Duplicate shell init or `home-manager` option collision | Setting `programs.zsh.enable` in both NixOS and Home Manager with conflicting defaults | Manage shell aliases/plugins in Home Manager; on NixOS only set `users.users.<name>.shell = pkgs.zsh;` and `programs.zsh.enable = true;` |
| Custom script fails with `No such file or directory` on NixOS | Hardcoded `#!/bin/bash` or `#!/usr/bin/python3` | Change shebang to `#!/usr/bin/env bash` or package via `pkgs.writeShellApplication` |
| Precompiled binary exits `No such file or directory` | Missing `/lib64/ld-linux-x86-64.so.2` | Enable `programs.nix-ld.enable = true;` in `configuration.nix` |

Next: start building and operating your first declarative machine in [NixOS host — install, configure, modules](../03-nixos-host/00-index.md) and [Installing NixOS](../03-nixos-host/01-install.md).

## Using NixOS as a WSL development host

NixOS under WSL can provide a Linux development environment while Windows remains the desktop host. Treat it as a development target with its own lifecycle: open the project through VS Code's **Reopen Folder in WSL** flow so terminals, language servers, and extensions run against the Linux filesystem and toolchain. Rebuilds can update the WSL distribution itself, so a first rebuild may restart or refresh services and show transient D-Bus errors; check the resulting system state before assuming the setup failed.

Keep editor integration and system configuration distinct. If an extension is available as a NixOS package or can be configured declaratively, prefer that for reproducibility; otherwise document the editor-side installation and verify it survives a WSL restart. The setup can also be used as a path toward cloud deployment, but choose an explicit deployment mechanism and keep secrets out of the repository.

Source note: [NixOS with WSL2 and VS Code](https://github.com/erwinkramer/xnos).

