---
title: 'system.stateVersion: What It Changes, and How to Bump It Without Losing Data'
---

# `system.stateVersion`: What It Changes, and How to Bump It Without Losing Data

`system.stateVersion` is the most misunderstood option in NixOS. It does **not** pin your Nixpkgs version, kernel release, or package versions—your flake lockfile or channel controls those. Instead, `system.stateVersion` records the NixOS release on which the host's persistent state was first initialized, acting as a compatibility floor that prevents future NixOS upgrades from silently changing on-disk data formats, database major versions, or default state paths.

![system.stateVersion: one string, many defaults](../../images/diagram-nixos-state-version.svg)

## What `system.stateVersion` Actually Controls

When a NixOS module introduces a backward-incompatible change to persistent state—for example, bumping the default `postgresql` major version or moving a daemon's `StateDirectory`—the module checks `lib.versionOlder config.system.stateVersion "<release>"` and preserves the older behavior for existing installations.

Common areas gated by `system.stateVersion` across Nixpkgs include:

| Subsystem | What `stateVersion` Preserves | Risk of Blindly Bumping |
| :--- | :--- | :--- |
| `services.postgresql` | Default `package` major version (`postgresql_15`, `_16`, `_17`) | PostgreSQL refuses to start against an older `PG_VERSION` data directory |
| `services.mysql` / `mariadb` | Default database engine version and data layout | Unmigrated InnoDB/Aria tablespaces fail to mount or require `mysql_upgrade` |
| `services.nextcloud` | Default PHP/Nextcloud major package | Skipping major versions breaks Nextcloud's sequential `occ upgrade` path |
| `services.grafana` / `prometheus` | Storage schema defaults and state directory paths | Service starts with an empty dashboard/TSDB or fails schema migration |
| `users` / `nix.settings` | Legacy UID/GID ranges or compatibility defaults | File ownership mismatches on persistent `/var/lib` volumes |

> [!CAUTION]
> Never bump `system.stateVersion` simply to match the NixOS channel or flake input you upgraded to. A host installed on 23.11 and upgraded to 25.11 or 26.05 is designed to keep `system.stateVersion = "23.11"` indefinitely unless you explicitly audit and migrate its stateful services.

## Inspecting What `stateVersion` Affects on Your Host

Before changing `system.stateVersion`, inspect every reference to `stateVersion` in your pinned `nixpkgs` revision and compare how your host evaluates before and after the change.

### 1. Search Nixpkgs Modules for `stateVersion` Gates

From your flake directory, query the exact `nixpkgs` input path and search `nixos/modules` for `stateVersion`:

```bash
NIXPKGS_PATH=$(nix flake metadata --json | jq -r '.locks.nodes.nixpkgs.locked | "nixpkgs"' 2>/dev/null || true)
# Or directly resolve the store path of the flake's nixpkgs input:
NIXPKGS_STORE=$(nix eval --raw .#nixosConfigurations.$(hostname).pkgs.path)
rg -n "stateVersion" "$NIXPKGS_STORE/nixos/modules"
```

### 2. Diff the System Closure Before and After

Create a temporary branch or edit `system.stateVersion` locally without switching, then run `nix build` and `nix store diff-closures` (or `nvd diff`) against `/run/current-system`:

```bash
# Build the candidate system without activating it
nixos-rebuild build --flake .#$(hostname)

# Compare package versions and closure changes
nix store diff-closures /run/current-system ./result
```

Any change to a database package (`postgresql-*`, `mariadb-*`), web application (`nextcloud-*`), or systemd unit file in the diff reveals a stateful boundary that `system.stateVersion` was holding steady.

## How to Bump `system.stateVersion` Safely

If you want to bring a long-lived host's `system.stateVersion` forward (for instance, after migrating all databases to current versions), follow a strict order of operations:

### 1. Pin Stateful Services Explicitly First

For every stateful service shown in `nix store diff-closures` that you are **not** migrating in this maintenance window, pin its package or path explicitly in your NixOS configuration:

```nix
{ pkgs, ... }:
{
  # Pin PostgreSQL explicitly before bumping stateVersion
  services.postgresql.package = pkgs.postgresql_16;
}
```

Re-run `nixos-rebuild build` and verify that `nix store diff-closures` shows zero unexpected package changes for pinned services.

### 2. Back Up and Migrate Target Data

If you *do* intend to adopt the new default version of a service (such as upgrading PostgreSQL 15 to 17):

1. Take a full verified backup (`pg_dumpall`, ZFS/Btrfs snapshot, or restic backup).
2. Perform the explicit migration procedure (`pg_upgrade` with both old and new binaries, or dump-and-restore into a fresh cluster).
3. Update the explicit `services.postgresql.package` (or remove the pin once `stateVersion` matches the new default).

### 3. Bump `system.stateVersion` and Verify

Once all stateful services are either explicitly pinned or migrated, update `system.stateVersion`:

```nix
{
  # Updated after PostgreSQL 17 migration and closure diff verification
  system.stateVersion = "25.11";
}
```

Test the resulting closure with `nixos-rebuild dry-activate` and then `nixos-rebuild switch`, checking `systemctl --failed` and service logs immediately afterward.

> [!NOTE]
> Home Manager maintains its own independent `home.stateVersion` option. It governs user-level XDG paths and application config formats (`~/.config` vs legacy `~/.` dotfiles) and must be audited separately from `system.stateVersion`.

## Failure Modes

- **PostgreSQL `FATAL: database files are incompatible with server`:** Caused by bumping `system.stateVersion` without pinning `services.postgresql.package` or running `pg_upgrade`. Revert `system.stateVersion` (or pin the previous `pkgs.postgresql_<old>` package) and rebuild; your `/var/lib/postgresql` data remains intact.
- **Silent data loss perception when `StateDirectory` moves:** When a module changes a service's data path behind a `stateVersion` gate, the service starts cleanly with a brand-new empty directory while the old data sits untouched in the previous path. Check `systemctl show -p StateDirectory <service>` before and after the bump.
- **Confusing `system.stateVersion` with security updates:** Leaving `system.stateVersion = "22.11"` on a 26.05 system does **not** hold back security patches for `openssl`, `systemd`, or the Linux kernel. Only stateful compatibility defaults are pinned.

For upgrading channels, flake inputs, and inspecting generation diffs, see [Rebuild and Generations](03-rebuild-and-generations.md) and [Flake-Based Host Configuration](02-flake-host.md).
