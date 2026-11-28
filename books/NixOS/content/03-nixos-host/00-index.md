---
title: NixOS host — install, configure, modules
---

# NixOS host — install, configure, modules

This part of the **standalone NixOS book** is organized by **topic** (normal book chapters), not by calendar day.

Read chapters in order within the part when learning; skip or skim freely when using the book as a reference.

---

## What this part is for

**NixOS host** turns the Concepts toolkit into **machine ownership**: install a disposable NixOS system, manage it with a flake (`nixosConfigurations`), rebuild and roll back safely, then configure users, network, packages, systemd, modules, boot, and filesystems.

You leave this part with a lab host whose **source of truth is a git flake**, not ad-hoc edits under `/etc/nixos` alone.

| Previous part | This part | Next part |
|---------------|-----------|-----------|
| Concepts — language, store, flakes | Install + configure one host | Home Manager, flake layout, lock discipline |

---

## Baseline (this book)

| Piece | Baseline |
|-------|----------|
| NixOS / nixpkgs | **26.05** “Yarara” |
| Nix | **2.35** line with `nix-command` + `flakes` (stock 26.05 is `nixVersions.stable`, 2.34.9 on the 13 November 2026 tip; `nix.package = pkgs.nixVersions.nix_2_35` is 2.35.3 on that tip). Upstream tag is 2.35.6. |
| Host management | `sudo nixos-rebuild switch --flake .#<host>` |
| Install target | **Disposable VM preferred** (not daily-driver only disk) |

---

## Learning outcomes

By the end of this part you should be able to:

1. Install NixOS 26.05 (UEFI-oriented) and document hardware/boot layout
2. Define `nixosConfigurations.<name>` and rebuild from a flake repo
3. Choose `switch` / `test` / `boot` / `build` and **rollback** generations
4. Declare users, SSH keys, and safe remote access habits
5. Configure networking and an explicit firewall that still allows admin access
6. Prefer `environment.systemPackages` vs `programs.*` deliberately
7. Ship custom **systemd** services and timers via Nix
8. Consume modules via options (`mkIf` / `mkDefault` literacy)
9. Write a small **custom module** with options, `mkIf`, and assertions
10. Document boot loader, kernel, and firmware choices
11. Inventory filesystems and classify **store vs state** (impermanence *idea*)
12. Declare every locale the host loads, and diagnose a missing-locale crash
13. Explain what `system.stateVersion` changes on a host, and move it only after diffing and pinning
14. Configure declarative Wayland compositors, GPU drivers (NVIDIA/CUDA, AMD/ROCm), `xdg-desktop-portal`, and Flatpak on workstations

---

## Prerequisites

| Required | Strongly recommended |
|----------|----------------------|
| Concepts part (or equivalent fluency) | Working flake + modern CLI habits |
| Hypervisor or spare machine | VM snapshots before boot/network experiments |
| Git for the host config repo | Console access for lockout recovery drills |

If you skipped Concepts, at least complete: store/closures, functions, flakes + devShell, modern CLI.

---

## Chapter map

| Chapter | Title | Focus |
|---------|-------|--------|
| [Installing NixOS](01-install.md) | ISO, UEFI, partition, first boot, snapshots |
| [Flake-defined hosts](02-flake-host.md) | `nixosConfigurations`, repo layout, first switch |
| [Rebuild and generations](03-rebuild-and-generations.md) | Modes, profile gens, rollback card |
| [Users and access](04-users-and-access.md) | wheel, SSH keys, password hygiene |
| [Networking and firewall](05-networking-firewall.md) | networkd/NM, ports, DNS, safety patterns |
| [Packages and programs](06-packages-and-programs.md) | systemPackages vs programs.*, closure discipline |
| [systemd via Nix](07-systemd-via-nix.md) | units, timers, absolute paths, inspect |
| [Modules as consumer](08-modules-as-consumer.md) | options, merge, mkIf/mkDefault, reading source |
| [Custom modules](09-custom-modules.md) | options + config, assertions, namespaces |
| [Boot and hardware](10-boot-and-hardware.md) | loader, kernel, firmware, recovery |
| [Filesystems and state](11-filesystems.md) | mounts, persist lists, store ≠ data |
| [Activation reload/restart deprecation](12-activation-reload-restart-deprecation.md) | leave activation lists; unit restartTriggers / reloadIfChanged |
| [Clevis LUKS askpass](13-clevis-luks-askpass.md) | Header tokens, Tang/TPM2, systemd Stage 1 unlock |
| [Specialisations](14-specialisations.md) | boot-menu alternate configs; activate vs reboot; vs containers |
| [Modular services](15-modular-services.md) | `system.services.<name>`, portable `process.argv`/`configData`, sub-services, package-exported modules, traps |
| [systemd in Stage 1](16-systemd-stage-1.md) | 26.05 initrd default; porting `*Commands` hooks; `/dev/root` and LUKS traps |
| [Locales and the locale archive](17-locales-and-locale-archive.md) | `i18n.extraLocales`/`extraLocaleSettings`, `LOCALE_ARCHIVE`, missing-locale crash, site-local locales without an overlay |
| [system.stateVersion](18-state-version.md) | what it selects (defaults only), diffing a bump, pin-then-bump, the empty-PostgreSQL trap, per-module `stateVersion` |
| [`/boot` Is Full](19-boot-partition-full.md) | ESP kernel/initrd copies, `configurationLimit`, why GC skips `/boot`, recovery |
| [Declarative Wayland and GPU workstations](20-declarative-wayland-and-gpu-workstations.md) | Hyprland/Niri/GNOME/Plasma, NVIDIA/ROCm/CUDA `nixpkgs` config, `xdg-desktop-portal`, `nix-flatpak` |

### Suggested learning paths

| Path | Order | Notes |
|------|-------|-------|
| **Linear (recommended)** | 01 → 20 | Each chapter assumes the flake host exists |
| **Already installed** | Start at 02; skim 01 for inventory | Still document hardware |
| **Ops recovery focus** | 03, 04, 05, 10, 11 | After a minimal flake host works |
| **Module author track** | 08 → 09 after 02–07 | Needs a living host config |

---

## Architecture sketch (part-level)

```text
git repo: ~/nixos-config
  flake.nix  →  nixosConfigurations.lab = nixosSystem { modules = [ … ] }
  hosts/lab/configuration.nix
  hosts/lab/hardware-configuration.nix
  modules/*.nix

sudo nixos-rebuild switch --flake .#lab
        │
        ▼
  evaluate modules → system derivation → realize → activate
        │
        ▼
  /nix/var/nix/profiles/system  (generations + boot entries)
```

---

## Safety rules for this part

1. Prefer a **VM** with snapshots before firewall, boot, or SSH lockout drills
2. Keep **console** access until key-based SSH is proven
3. Use `nixos-rebuild **test**` for risky network/firewall changes, then `switch`
4. Never put private keys or live passwords in the flake
5. Treat `hardware-configuration.nix` UUIDs as machine-specific truth
6. Remember: **rollback restores system closure, not `/var` databases**

---

## Lab workspace convention

On the lab host (or mirrored on your workstation):

```bash
mkdir -p ~/nixos-config/{hosts/lab,modules,docs}
cd ~/nixos-config
git init
```

Rebuild command of record:

```bash
sudo nixos-rebuild switch --flake .#lab
```

Document hostname, flake attr, and hypervisor network mode in `README.md`.

---

## Part gate (before Home / flake layout)

- [ ] Disposable NixOS **26.05** lab boots
- [ ] Flake `nixosConfigurations.<host>` is source of truth
- [ ] Successful `switch --flake` and a documented **rollback** path
- [ ] SSH key admin user; no private keys in git
- [ ] Firewall enabled with explicit SSH allow
- [ ] Daily tools declared (not only `nix profile`)
- [ ] At least one custom systemd unit and one custom module
- [ ] Boot + filesystem docs exist; store vs state explained

---

## Further depth (this book only)

| After this part… | Go to |
|------------------|-------|
| Home Manager, direnv, flake-parts | Part **Home and flake layout** |
| sops, hardening, services, TLS | Part **Services and security** |
| Disko, impermanence, deploy, tests | Part **Ops and fleet** |
| Module system internals | Part **Internals** |
| Capstone multi-service host | Part **Capstone** / **Projects** |

---

## How to use this part as a reference

- Jump via chapter titles when debugging (“firewall”, “generations”, “custom modules”)
- Keep a **rollback card** (`docs/rollback.md`) updated as you learn boot and SSH
- Prefer options on [search.nixos.org](https://search.nixos.org/options) with **26.05** selected
- Do not link or depend on any external day-numbered curriculum; this book is self-contained

When later parts say “on your lab host,” they mean the machine and flake built here.
