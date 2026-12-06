---
title: Nix and NixOS Version Reference
---

# Nix and NixOS Version Reference

Operational debugging, upgrade planning, and CI parity in NixOS require tracking four independent version axes rather than a single OS version number. A host can run NixOS `26.05` packages evaluated by Nix `2.36`, booted with `system.stateVersion = "24.11"`, and managed by a user environment pinned to `home.stateVersion = "25.05"`. Conflating these axes leads to broken database upgrades, evaluator flag mismatches, and silent drift between `nixos-rebuild` and ad-hoc shell commands.

## The Four Version Axes

Every NixOS host and flake repository carries four distinct version identifiers:

| Axis | What It Identifies | Where It Lives | Changes On |
| :--- | :--- | :--- | :--- |
| **Nix implementation** | Evaluator, store daemon, and CLI (`CppNix`, `Lix`, `Determinate Nix`) | `nix.package` / `/run/current-system/sw/bin/nix` | `nix.package` bump or installer upgrade |
| **Nixpkgs / NixOS release** | Package set, kernel, systemd, and NixOS module tree | `flake.lock` (`nixpkgs` node) or root `nix-channel` | `nix flake update` or `nix-channel --update` |
| **`system.stateVersion`** | Backward-compatibility floor for stateful NixOS modules | `configuration.nix` / host module | Never during normal upgrades; only on fresh install or manual data migration |
| **`home.stateVersion`** | Backward-compatibility floor for Home Manager XDG/config defaults | `home.nix` / Home Manager module | Never during normal upgrades; only after migrating user state |

### Inspecting All Four Axes on a Live Host

Run these commands directly on a target machine to capture an exact version inventory before debugging or upgrading:

```bash
# 1. Nix client and daemon versions
nix --version
nix store ping --store daemon --json | jq .

# 2. Active NixOS release, nixpkgs revision, and configuration revision
nixos-version --json | jq .

# 3. Compare currently active closure vs booted kernel/initrd closure
readlink /run/current-system /run/booted-system

# 4. Inspect locked nixpkgs commit in a flake repository
nix flake metadata --json | jq '.locks.nodes.nixpkgs.locked'
```

If `/run/current-system` and `/run/booted-system` diverge, a `nixos-rebuild switch` updated user-space services without rebooting into the new kernel, initrd, or `systemd` PID 1.

> [!NOTE]
> `nixos-version --json` reports `nixpkgsRevision` and `configurationRevision` only when the system was built from a clean Git tree or flake with a `nixpkgs` rev. Dirty Git working trees omit `configurationRevision` to prevent false provenance claims.

## NixOS Release Trains and Support Lifecycle

NixOS cuts two stable releases per year—in May (`YY.05`) and November (`YY.11`)—alongside continuous rolling branches. Before cutting a stable branch, release managers run a Zero Hydra Failures (ZHF) stabilization window to clear build regressions and verify the `nixosTests` VM integration suite.

### Branch and Channel Matrix (2025–2026)

| Branch / Channel | Cadence | Security & Backport Policy | Recommended Workload |
| :--- | :--- | :--- | :--- |
| `nixos-26.05` | Current stable (May 2026) | Security patches, bug fixes, no breaking module renames | Production servers, fleets, and primary workstations |
| `nixos-25.11` | Previous stable (Nov 2025) | Supported until ~1 month after `26.05` release, then EOL | Hosts mid-migration to `26.05` |
| `nixos-25.05` | Legacy stable (May 2025) | End-of-life; no security backports | Decommission or upgrade immediately |
| `nixos-26.05-small` | Fast-track server subset | Same base as `26.05`, smaller Hydra test gate for faster security delivery | Headless servers and CI runners needing rapid CVE turnaround |
| `nixos-unstable` | Rolling integration | Advances whenever Hydra `tested` jobset passes | Developer laptops, bleeding-edge toolchains, selective overlays |
| `nixpkgs-unstable` | Rolling package-only | Advances faster than `nixos-unstable` (no full NixOS VM gate) | Non-NixOS Linux/macOS dev shells and standalone Home Manager |

> [!WARNING]
> Running an end-of-life release such as `nixos-24.11` or `nixos-25.05` in production leaves the kernel, OpenSSL, OpenSSH, and `systemd` unpatched. Stable NixOS branches do not receive long-term support (LTS) beyond the ~7-month window ending roughly one month after the next release.

### Mixing Stable Base with Selective Unstable Packages

Production hosts should track the current stable release (`nixos-26.05`) for kernel, `systemd`, and module stability, while pulling individual fast-moving developer tools from `nixos-unstable` via a dedicated flake input:

```nix
# flake.nix excerpt: stable system closure + selective unstable packages
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    nixpkgs-unstable.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs = { self, nixpkgs, nixpkgs-unstable, ... }:
    let
      system = "x86_64-linux";
      unstablePkgs = import nixpkgs-unstable {
        inherit system;
        config.allowUnfree = true;
      };
    in {
      nixosConfigurations.app-01 = nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [
          ({ pkgs, ... }: {
            environment.systemPackages = [
              pkgs.postgresql_16
              unstablePkgs.neovim
              unstablePkgs.nil
            ];
          })
        ];
      };
    };
}
```

For broader lifecycle planning across hosts, see [current Nix and NixOS](../16-misc/01-current-nix-and-nixos.md) and [upgrade planning](../08-internals/10-upgrade-planning.md).

## Nix Implementations and Feature Matrix

In 2025–2026, three Nix implementations share the `nixpkgs` evaluator ecosystem and store format while differing in release cadence, diagnostics, and enterprise features:

| Implementation | Upstream Base | Key Characteristics | NixOS Selection |
| :--- | :--- | :--- | :--- |
| **CppNix (`2.24`–`2.36+`)** | `NixOS/nix` | Reference implementation; lazy-tree work, cgroups, `auto-allocate-uids`, `--eval-profiler` | Default (`pkgs.nix`) |
| **Lix** | `lix.systems` | Fork prioritizing strict evaluator behavior, cleaner error traces, conservative CLI | `nix.package = pkgs.lix;` |
| **Determinate Nix** | Determinate Systems | Parallel evaluation, `determinate-nixd`, FlakeHub cache integration | Determinate NixOS module |

For installation mechanics, daemon supervision, and `nix-installer` receipt handling on non-NixOS hosts, see [Nix 2.36 and the official installer](../16-misc/13-nix-2-36-release-and-installer.md).

### Standardized `nix.settings` Baseline

Declare evaluator and store daemon behavior explicitly in NixOS configuration so interactive shells, `sudo`, and CI runners evaluate with identical semantics:

```nix
{ pkgs, ... }:
{
  # Pin explicitly to upstream Nix or pkgs.lix
  nix.package = pkgs.nixVersions.nix_2_36 or pkgs.nix;

  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    auto-optimise-store = true;
    use-cgroups = true;
    auto-allocate-uids = true;
    trusted-users = [ "root" "@wheel" ];
    fallback = true;
  };
}
```

> [!TIP]
> Set `fallback = true` on production build hosts so a temporary binary-cache outage or `404` on a substituter falls back to local building rather than failing the deployment.

### Key `experimental-features` Reference

| Feature Flag | Purpose | Safe for Production? |
| :--- | :--- | :--- |
| `nix-command` | Enables unified `nix build`, `nix eval`, `nix develop`, `nix store` CLI | Yes; standard baseline |
| `flakes` | Enables `flake.nix`, `flake.lock`, and hermetic input pinning | Yes; standard baseline |
| `cgroups` | Runs each build inside a dedicated systemd cgroup for clean teardown | Yes on Linux with systemd |
| `auto-allocate-uids` | Replaces static `nixbld1`..`nixbld32` pool with dynamic ephemeral UIDs | Yes on Linux with `use-cgroups = true` |
| `ca-derivations` | Content-addressed store paths instead of input-addressed hashes | Experimental; avoid on shared caches unless all builders match |

## Compatibility Floors: `system.stateVersion` and `home.stateVersion`

`system.stateVersion` does **not** select which NixOS release or package versions you run. It is a frozen compatibility anchor recording the NixOS release on which the host's persistent state (databases, `/var/lib` layouts, default UIDs) was originally initialized.

When NixOS modules introduce a breaking default change—such as bumping the default PostgreSQL major version from `15` to `16`, changing a service's `dataDir`, or altering firewall/stateful unit defaults—the module checks `lib.versionOlder config.system.stateVersion "25.11"` and preserves the older layout for existing hosts while giving fresh installs the new default.

```nix
# Correct: stateVersion stays at the original install release across upgrades
{
  system.stateVersion = "24.11";
}
```

> [!CAUTION]
> Never bump `system.stateVersion` as part of a routine `25.11` -> `26.05` upgrade. Changing `stateVersion` silently alters default stateful package versions (for example `services.postgresql.package`), causing databases to fail to start against incompatible on-disk data directories.

If you want a newer database major version, set the package explicitly (`services.postgresql.package = pkgs.postgresql_16;`) and run `pg_upgrade` or a dump/restore migration rather than touching `system.stateVersion`. See [stateVersion](../03-nixos-host/18-state-version.md) for the full module mechanics.

## Pinning, Lockfiles, and Reproducible Upgrades

### `flake.lock` Anatomy and Selective Updates

A `flake.lock` file pins every input to an exact Git commit (`rev`), timestamp (`lastModified`), and content hash (`narHash`). Inspecting and updating inputs selectively prevents unrelated dependencies from churning during security updates:

```bash
# Update only nixpkgs while leaving home-manager, disko, and sops-nix pinned
nix flake update nixpkgs

# Inspect the diff in locked commits before rebuilding
git diff flake.lock

# Verify the target host closure builds before switching
nixos-rebuild build --flake .#app-01
```

### Deduplicating Inputs with `follows`

Third-party flakes (`home-manager`, `sops-nix`, `disko`, `lanzaboote`) declare their own `nixpkgs` input. Without `follows`, Nix evaluates and downloads multiple separate `nixpkgs` trees, inflating evaluation memory and build closures:

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

    home-manager = {
      url = "github:nix-community/home-manager/release-26.05";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    sops-nix = {
      url = "github:Mic92/sops-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };
}
```

### Eliminating `nix-channel` and `NIX_PATH` Drift

On flake-managed hosts, legacy channels and `NIX_PATH` entries frequently cause `nix-shell -p` or `nix run nixpkgs#...` to pull packages from an unpinned or stale `nixpkgs` checkout that differs from the running system. Disable channels and bind both the flake registry and `NIX_PATH` to the locked `nixpkgs` input:

```nix
{ inputs, ... }:
{
  nix.channel.enable = false;
  nix.registry.nixpkgs.flake = inputs.nixpkgs;
  nix.nixPath = [ "nixpkgs=${inputs.nixpkgs}" ];
}
```

## Version-Drift Failure Modes and Diagnostics

| Failure Mode | Symptom | Root Cause | Diagnostic & Fix |
| :--- | :--- | :--- | :--- |
| **Client / daemon mismatch** | `error: unexpected Nix daemon message` or unsupported flag errors after upgrade | `nix` CLI upgraded in user profile while `nix-daemon` still runs an older binary | Compare `nix --version` and `nix store ping --store daemon`; run `sudo systemctl restart nix-daemon` |
| **Channel vs flake split** | `nix-shell -p python3` provides a different version than `nixos-rebuild` | Root or user `~/.nix-channels` overrides `NIX_PATH` | Run `nix-channel --list` and `echo $NIX_PATH`; disable channels via `nix.channel.enable = false` |
| **Multi-`nixpkgs` eval OOM** | `nixos-rebuild` killed by OOM killer on 2–4 GB hosts | Missing `inputs.*.inputs.nixpkgs.follows = "nixpkgs"` evaluates 3+ `nixpkgs` copies | Run `nix flake metadata` to spot duplicate `nixpkgs` nodes; add `follows` or build remotely |
| **Stateful service crash after upgrade** | `postgresql.service` fails with `database files are incompatible with server` | `system.stateVersion` was bumped during an OS upgrade | Revert `system.stateVersion`, pin `services.postgresql.package` to the old major version, then migrate data |
| **Evaluator flag rejection** | `error: experimental Nix feature 'flakes' is disabled` under `sudo` or CI | Flags set only in `~/.config/nix/nix.conf`, not system-wide `/etc/nix/nix.conf` | Declare `nix.settings.experimental-features = [ "nix-command" "flakes" ];` in NixOS config |
| **Stale `ca-derivations` cache miss** | Local rebuilds trigger despite identical inputs on shared cache | Client has `ca-derivations` enabled while remote builder/cache uses input-addressed paths | Align `experimental-features` across all builders, caches, and workstations |
