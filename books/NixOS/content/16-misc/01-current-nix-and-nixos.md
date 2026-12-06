---
title: Current Nix and NixOS
---

# Current Nix and NixOS

Production NixOS engineering in 2025–2026 operates across a fast-moving but well-defined baseline: six-month NixOS release trains (`25.05`, `25.11`, `26.05`), multiple compatible Nix implementations (CppNix, Lix, and Determinate Nix), and modern system defaults centered on `systemd` Stage 1, `nftables`, and declarative disk/secret management. Knowing how these pieces fit together prevents subtle mismatches between documentation, CI runners, and deployed hosts.

## NixOS Release Cadence and Support Windows

NixOS cuts two stable branches per year—in May (`YY.05`) and November (`YY.11`)—alongside the rolling `nixos-unstable` branch.

| Branch | Role | Typical Lifecycle | Best Fit |
|---|---|---|---|
| `nixos-25.11` | Previous stable | Supported until ~1 month after `26.05` release | Legacy hosts mid-migration |
| `nixos-26.05` | Current stable | 6 months active + ~1 month overlap | Production servers, fleets, and workstations |
| `nixos-unstable` | Rolling integration | Continuous updates after Hydra tests pass | Developer laptops, bleeding-edge packages, overlays |

Before cutting a `YY.05` or `YY.11` release, the community runs a **Zero Hydra Failures (ZHF)** stabilization phase to fix broken builds and regression-test core `nixosTests` VM suites. Once released, stable branches receive security backports and bug fixes without breaking module APIs.

### Inspecting a Running Host

Never guess which release or nixpkgs revision a server is running. Query the active system profile directly:

```bash
# Show NixOS version, nixpkgs revision, and configuration revision
nixos-version --json

# Compare the active system closure against the booted kernel/initrd
readlink /run/current-system /run/booted-system

# Inspect the pinned nixpkgs commit in a flake-based repo
nix flake metadata --json | jq '.locks.nodes.nixpkgs.locked'
```

## The Nix Implementation Landscape

While `nixpkgs` and the NixOS module system remain the shared foundation, three Nix implementations are widely used in 2025–2026:

1. **Upstream CppNix (`2.24`–`2.36+`)**: The reference implementation shipped by default in NixOS. Recent releases focus on lazy-tree evaluation performance, `nix` CLI stabilization, and incremental store/protocol refinements (detailed further in [Nix 2.36 Release and Installer](13-nix-2-36-release-and-installer.md)).
2. **Lix**: A community-maintained fork of CppNix prioritizing evaluator strictness, bug fixes, predictable error messages, and conservative CLI ergonomics. Selectable declaratively on NixOS via `nix.package = pkgs.lix;`.
3. **Determinate Nix**: A downstream distribution of Nix tailored for enterprise CI and fleet ergonomics, featuring parallel evaluation optimizations, `determinate-nixd`, and FlakeHub integration.

```nix
# Example: pinning Lix or a specific Nix package on a NixOS host
{ pkgs, ... }:
{
  nix.package = pkgs.lix;

  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    auto-optimise-store = true;
  };
}
```

> [!NOTE]
> Regardless of whether you run CppNix, Lix, or Determinate Nix, keep `flake.nix` inputs, outputs, and NixOS modules compatible with standard Nix syntax so any contributor or CI runner can evaluate the repository.

## Modern NixOS System Defaults

Configurations written in 2025–2026 increasingly standardize on a clean set of modern NixOS subsystems:

- **Initrd (`systemd` Stage 1)**: `boot.initrd.systemd.enable = true` replaces legacy scripted `initrd` stages with `systemd` units, enabling cleaner TPM2/Clevis LUKS unlocking, network-bound disk encryption, and `systemd-bless-boot` boot counting.
- **Networking & Firewall**: `networking.nftables.enable = true` replaces legacy `iptables` wrappers with native atomic `nftables` rulesets, while `systemd-networkd` (`networking.useNetworkd = true`) handles server interfaces and WireGuard cleanly.
- **Declarative Storage & Ephemeral Roots**: `disko` defines GPT partitions, LUKS2, Btrfs subvolumes, and ZFS pools in Nix, often paired with `impermanence` or `tmpfs` root filesystems.
- **Secrets**: `sops-nix` (age/YubiKey/SSH-key encryption) and `agenix` decrypt secrets into `/run/secrets` at activation time without ever writing plaintext into `/nix/store`.
- **Desktop & Audio**: Wayland compositors (`niri`, `hyprland`, `sway`, GNOME, Plasma 6) paired with `services.pipewire` and `xdg-desktop-portal` replace legacy X11/PulseAudio setups.

## Common Version and Tooling Pitfalls

| Pitfall | Symptom | Root Cause | Fix |
|---|---|---|---|
| Mixed `nix-channel` and `flake.lock` | `nix-shell -p foo` installs a different version than `nixos-rebuild` | `NIX_PATH` still points to an old `/nix/var/nix/profiles/per-user/root/channels` | Set `nix.channel.enable = false;` and pin `nix.registry.nixpkgs.flake = nixpkgs;` |
| Bumping `system.stateVersion` on upgrade | PostgreSQL or stateful service fails to start after upgrading to `26.05` | Changing `stateVersion` altered default `dataDir` or package major version | Keep `system.stateVersion` at the original install release; upgrade stateful schemas explicitly |
| Evaluator mismatch on `experimental-features` | `error: experimental Nix feature 'flakes' is disabled` in CI or sudo | `nix.settings.experimental-features` omitted or overridden by user `~/.config/nix/nix.conf` | Set `experimental-features = [ "nix-command" "flakes" ]` in `/etc/nix/nix.conf` via NixOS |
| Evaluation OOM on 1–2 GB VPS | `nixos-rebuild switch` killed by kernel OOM killer | Evaluating `nixpkgs` + building Rust/Go derivations directly on a tiny target | Evaluate and build on a workstation or CI runner, then deploy with Colmena or `--build-host` |

> [!TIP]
> On flake-managed hosts, disable legacy channels (`nix.channel.enable = false`) and map the system registry to your locked `nixpkgs` input (`nix.registry.nixpkgs.flake = nixpkgs;`). That guarantees `nix shell nixpkgs#ripgrep` uses the exact same `nixpkgs` commit as the running system.
