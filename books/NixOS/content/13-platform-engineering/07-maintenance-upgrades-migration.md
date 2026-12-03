---
title: Maintenance, Upgrades, and Migration
---

# Maintenance, Upgrades, and Migration

Operating NixOS in production over multi-year lifecycles requires disciplined lockfile hygiene, deliberate release upgrades, and safe state migrations. Because NixOS separates stateless system closures (`/nix/store`) from mutable runtime state (`/var/lib`, `/etc/ssh`, databases), upgrades are atomic at the binary layer—but stateful migrations still require explicit operational care.

## Flake Lockfile Hygiene and Update Cadence

A `flake.lock` file pins every input (`nixpkgs`, `home-manager`, `disko`, `sops-nix`) to an exact Git revision and NAR hash. Treat lockfile updates like dependency upgrades in application code: scoped, tested in CI, and reviewed before rollout.

### Selective vs. Full Updates

Running `nix flake update` without arguments bumps every input simultaneously, making regression bisection difficult. Update individual inputs selectively:

```bash
# Update only a security-critical overlay or application input
nix flake update auth-api

# Update nixpkgs on its own PR so kernel/glibc diffs are isolated
nix flake update nixpkgs
```

Automate weekly `nixpkgs` PRs in CI so your fleet never falls two releases behind, and inspect closure diffs before merging:

```bash
# Build current main vs. updated branch and inspect package version deltas
nix build .#nixosConfigurations.prod-01.config.system.build.toplevel -o result-new
nvd diff /run/current-system ./result-new
```

`nvd diff` (or `nix store diff-closures`) lists every added, removed, and upgraded package—highlighting kernel, `systemd`, `openssl`, and `postgresql` version jumps at a glance.

## Safe NixOS Release Upgrades

NixOS releases twice yearly (`YY.05` and `YY.11`), with each release receiving security backports for roughly seven months. Upgrading between releases involves changing the `nixpkgs` branch in `flake.nix`, updating `flake.lock`, and addressing release-notes deprecations.

```nix
# flake.nix
inputs = {
  nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
  # Matching release branch for home-manager
  home-manager = {
    url = "github:nix-community/home-manager/release-25.11";
    inputs.nixpkgs.follows = "nixpkgs";
  };
};
```

### The `system.stateVersion` Invariant

`system.stateVersion` records the NixOS release under which the host was **originally provisioned**, not the release it is currently running. NixOS modules inspect `system.stateVersion` to preserve backwards-compatible defaults for stateful subsystems—most importantly database major versions (`services.postgresql.package`), default filesystem paths, and UID/GID allocations.

> [!CAUTION]
> Never bump `system.stateVersion` during a routine NixOS upgrade. Changing `system.stateVersion` from `"24.11"` to `"25.11"` can silently switch `services.postgresql.package` from PostgreSQL 16 to 17, causing `postgresql.service` to fail on boot because the on-disk `/var/lib/postgresql/16` data directory is incompatible with PostgreSQL 17 binaries.

### Upgrading Stateful Services (PostgreSQL Example)

When you intentionally upgrade a stateful database major version, perform an explicit `pg_upgrade` migration rather than relying on `stateVersion` changes:

1. Pin the current package explicitly in `services.postgresql.package = pkgs.postgresql_16;` before upgrading NixOS.
2. Dump or prepare a staging snapshot, then run a dedicated `upgrade-pg-cluster` script using `pkgs.postgresql_17`:

```bash
#!/usr/bin/env bash
set -euo pipefail

# Stop PostgreSQL before running pg_upgrade
sudo systemctl stop postgresql

OLD_BIN="/nix/store/...-postgresql-16.x/bin"
NEW_BIN="/nix/store/...-postgresql-17.x/bin"
OLD_DATA="/var/lib/postgresql/16"
NEW_DATA="/var/lib/postgresql/17"

sudo install -d -m 0700 -o postgres -g postgres "$NEW_DATA"
sudo -u postgres "$NEW_BIN/initdb" -D "$NEW_DATA" --encoding=UTF8 --locale=C.UTF-8

sudo -u postgres "$NEW_BIN/pg_upgrade" \
  --old-bindir="$OLD_BIN" \
  --new-bindir="$NEW_BIN" \
  --old-datadir="$OLD_DATA" \
  --new-datadir="$NEW_DATA" \
  --link
```

3. Update `services.postgresql.package = pkgs.postgresql_17;`, run `nixos-rebuild switch`, and verify queries before deleting `/var/lib/postgresql/16`.

### `nixos-rebuild boot` vs. `switch`

For minor package updates, `nixos-rebuild switch` activates changes live. For major release upgrades that swap `glibc`, `systemd`, or the Linux kernel, prefer `nixos-rebuild boot` followed by a planned reboot:

```bash
# Stage the new generation as the next boot target without disrupting running PIDs
sudo nixos-rebuild boot --flake .#prod-01
sudo systemctl reboot
```

`boot` avoids transient mismatches where long-running daemons still hold old NSS/PAM shared libraries while `systemd` has already reloaded unit definitions.

## Migrating Legacy Systems to Declarative Flakes

Teams adopting NixOS or migrating older `/etc/nixos/configuration.nix` hosts to a unified flake monorepo should migrate incrementally rather than rewriting everything at once.

### Phase 1: Wrap Existing `configuration.nix` in a Flake

Keep `configuration.nix` and `hardware-configuration.nix` intact and expose them through `flake.nix`:

```nix
# flake.nix
{
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";

  outputs = { self, nixpkgs }: {
    nixosConfigurations.legacy-app-01 = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        ./hosts/legacy-app-01/configuration.nix
        ./hosts/legacy-app-01/hardware-configuration.nix
      ];
    };
  };
}
```

### Phase 2: Extract Shared Modules and Secrets

Move duplicated firewall, SSH, monitoring, and user rules out of per-host `configuration.nix` files into reusable modules under `modules/`. Replace imperative `/etc` secrets or manual `scp` steps with `sops-nix` or `agenix` encrypted at rest in Git.

### Phase 3: Automate Provisioning and Disk Layouts

For new hosts replacing legacy pets, replace manual partitioning with declarative `disko` layouts and `nixos-anywhere` so any machine can be reprovisioned from bare metal in minutes.

## Garbage Collection and Boot Partition Hygiene

Unbounded generations eventually exhaust either `/` (`/nix/store`) or `/boot` (the EFI System Partition, often only 512 MB–1 GB).

Configure automated retention policies on every NixOS host:

```nix
{
  # Keep at most 10 boot entries on /boot so the ESP never fills up
  boot.loader.systemd-boot.configurationLimit = 10;

  # Prune old store paths weekly while retaining the last 14 days of generations
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 14d";
  };

  nix.settings.auto-optimise-store = true;
}
```

> [!WARNING]
> Never run `nix-collect-garbage -d` immediately before a kernel or bootloader upgrade. Deleting all old generations removes your ability to select a known-good kernel from the boot menu if the new generation fails to mount `/` or initialize networking.

## Common Failure Modes

- **`/boot` full during `nixos-rebuild switch`**: When the EFI System Partition runs out of space, `systemd-boot` or `grub` installation aborts mid-switch, leaving an incomplete boot entry. Lower `boot.loader.systemd-boot.configurationLimit` to `5`–`10`, run `nix-collect-garbage --delete-older-than 7d`, and re-run `nixos-rebuild boot`.
- **Renamed or removed NixOS options on upgrade**: Major releases remove deprecated module options (for example, `services.xserver.enable` sub-options or renamed service settings). Run `nix-eval-jobs` against all `nixosConfigurations` in CI immediately after bumping `nixpkgs` to catch `The option ... does not exist` errors across the entire fleet at once.
- **Unpinned `channels` overriding flake expectations**: Legacy scripts calling `nix-shell -p ...` without flakes read `<nixpkgs>` from root's `nix-channel` rather than your `flake.lock`. Align `nix.registry.nixpkgs.flake = inputs.nixpkgs;` and set `nix.nixPath = [ "nixpkgs=${inputs.nixpkgs}" ];` so ad-hoc CLI commands on the host match the system's pinned `nixpkgs` revision.
