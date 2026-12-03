---
title: NixOS host — install, configure, modules
---

# NixOS host — install, configure, modules

NixOS turns the entire operating system—kernel, initrd, filesystems, bootloader, networking, users, and systemd services—into a single declarative derivation built from a flake. Instead of mutating `/etc` and `/usr` in place, every change evaluates to a new immutable system tree under `/nix/store`, links `/run/current-system`, and registers a rollback-ready generation in the bootloader.

## Architecture of a NixOS host

```text
flake.nix + flake.lock
        │
        ▼  nixpkgs.lib.nixosSystem { modules = [ ... ]; }
┌──────────────────────────────────────────────────────────┐
│ Module evaluation (configuration.nix + hardware + custom) │
└───────┬──────────────────────────────────────────────────┘
        │
        ▼  nixos-rebuild switch --flake .#<host>
/nix/store/<hash>-nixos-system-<host>-<version>/
  ├── kernel / initrd  ──►  /boot (systemd-boot / GRUB / Limine)
  ├── etc/             ──►  /etc  (managed symlinks)
  ├── sw/              ──►  /run/current-system/sw (systemPackages)
  └── systemd/         ──►  systemd units reloaded/restarted
```

Because `/nix/var/nix/profiles/system` records every successful `switch` or `boot`, recovering from a broken network rule, bad kernel parameter, or misconfigured service requires rebooting into the previous generation or running `nixos-rebuild switch --rollback`.

## Chapters in this part

| Chapter | Scope |
|---------|-------|
| [Installing NixOS](01-install.md) | Interactive UEFI/LUKS/Btrfs install and unattended `disko` + `nixos-anywhere` provisioning |
| [Flake-defined hosts](02-flake-host.md) | Defining `nixosConfigurations` in `flake.nix`, repo layout, and `nixos-rebuild` |
| [Rebuild and generations](03-rebuild-and-generations.md) | `switch`, `boot`, `test`, `dry-build`, `build-vm`, and generation rollbacks |
| [Users and access](04-users-and-access.md) | Declarative users, `mutableUsers = false`, SSH keys, `sudo`, and `doas` |
| [Networking and firewall](05-networking-firewall.md) | NetworkManager, `systemd-networkd`, static IPs, DNS, and nftables firewall |
| [Packages and programs](06-packages-and-programs.md) | `environment.systemPackages` vs `programs.*`, `allowUnfree`, and `nix-ld` |
| [Systemd via Nix](07-systemd-via-nix.md) | Writing `systemd.services`, timers, sockets, hardening, and `DynamicUser` |
| [Modules as consumer](08-modules-as-consumer.md) | Reading NixOS module options, `mkDefault`, `mkForce`, and `mkIf` priority |
| [Custom modules](09-custom-modules.md) | Authoring reusable `options` + `config` modules with `lib.types` validation |
| [Boot and hardware](10-boot-and-hardware.md) | Bootloaders, kernel selection, initrd modules, microcode, and firmware |
| [Filesystems](11-filesystems.md) | `fileSystems`, Btrfs subvolumes, ZFS, swap/zram, and `fstab` generation |
| [Activation, reload, restart, deprecation](12-activation-reload-restart-deprecation.md) | Activation scripts, `switch-to-configuration`, unit restarts, and `assertions` |
| [Clevis, LUKS, and askpass](13-clevis-luks-askpass.md) | Automated TPM2/Tang disk unlocking and remote SSH initrd unlock |
| [Specialisations](14-specialisations.md) | Multi-profile boot variants (GPU offload, travel, debug) from one host |
| [Modular services](15-modular-services.md) | Composing portable service modules across hosts and containers |
| [Systemd stage 1](16-systemd-stage-1.md) | `boot.initrd.systemd.enable` for parallel, unit-driven early boot |
| [Locales and locale-archive](17-locales-and-locale-archive.md) | `i18n.defaultLocale`, `supportedLocales`, and `LOCALE_ARCHIVE` behavior |
| [State version](18-state-version.md) | What `system.stateVersion` controls and why it stays pinned after install |
| [Boot partition full](19-boot-partition-full.md) | Recovering from an exhausted `/boot` ESP and setting retention limits |
| [Declarative Wayland and GPU workstations](20-declarative-wayland-and-gpu-workstations.md) | PipeWire, Sway/Hyprland/GNOME, Mesa, NVIDIA, and hardware acceleration |

## Study tracks

| Track | Recommended sequence |
|-------|----------------------|
| **First bare-metal or VM host** | [Install](01-install.md) → [Flake-defined hosts](02-flake-host.md) → [Rebuild and generations](03-rebuild-and-generations.md) → [Users and access](04-users-and-access.md) → [Networking and firewall](05-networking-firewall.md) |
| **Module engineering** | [Packages and programs](06-packages-and-programs.md) → [Systemd via Nix](07-systemd-via-nix.md) → [Modules as consumer](08-modules-as-consumer.md) → [Custom modules](09-custom-modules.md) → [Activation and deprecation](12-activation-reload-restart-deprecation.md) |
| **Storage, boot, and security** | [Boot and hardware](10-boot-and-hardware.md) → [Filesystems](11-filesystems.md) → [Systemd stage 1](16-systemd-stage-1.md) → [Clevis and LUKS](13-clevis-luks-askpass.md) → [Boot partition full](19-boot-partition-full.md) |

## Part readiness gate

Before moving on to multi-host flake architectures and secrets management, verify you can perform these operations on a test host or VM:

1. Provision a UEFI NixOS host with an adequately sized `/boot` ESP (`>= 1 GiB`) and declarative `flake.nix`.
2. Add a service, rebuild with `nixos-rebuild switch --flake .#<host>`, and roll back to the prior generation.
3. Author a custom NixOS module with typed `options` and `mkIf` `config` that configures a hardened `systemd` unit.
4. Diagnose a failed activation or boot stage using `systemctl --failed` and `journalctl -b`.

Begin with [Installing NixOS](01-install.md).
