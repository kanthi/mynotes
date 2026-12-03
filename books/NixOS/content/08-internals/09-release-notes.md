---
title: Reading release notes (26.05)
---

# Reading release notes (26.05)

NixOS follows a strict six-month release cadence (`YY.05` in May and `YY.11` in November). Every stable release—such as `nixos-26.05`—cuts a release branch from `nixos-unstable`, stabilizes through Zero Hydra Failures (ZHF), and receives security and bugfix backports for roughly seven months until the following release plus one month of overlap. Treating a major NixOS upgrade as a blind `nix flake update && nixos-rebuild switch` risks database lockouts, renamed service failures, and unbootable kernels; reading the release notes systematically before building prevents those outages.

## Anatomy of a NixOS release cycle

1. **Branch-off and ZHF**: `nixos-26.05` branches from `nixos-unstable` a few weeks before release. Maintainers triage failing Hydra jobs and merge breaking module cleanups before branching.
2. **Release notes publication**: The `nixos/doc/manual/release-notes/rl-2605.section.md` file in `nixpkgs` aggregates every breaking change, new module, and major package bump into four key sections:
   - **Highlights / New Services**: Newly added NixOS modules and major platform features.
   - **Backward Incompatibilities**: Removed options, renamed `services.*` attributes, changed security defaults, and dropped packages.
   - **Major Package & Toolchain Upgrades**: Kernel LTS bumps, `systemd`, `glibc`, PostgreSQL, MariaDB, Python, Go, and Rust default version shifts.
   - **Other Notable Changes**: Subtle behavioral changes in networking, bootloaders, or desktop stacks.

## What to audit first in 26.05 release notes

Scan the release notes in priority order against your host's `flake.nix` and `configuration.nix`:

### 1. Backward incompatibilities and removed options

Search the release notes for every `services.*`, `programs.*`, `boot.*`, and `networking.*` module your fleet enables. Common breaking patterns across NixOS releases include:

- **Option renames and removals**: Deprecated options from `25.05`/`25.11` are routinely turned into hard `throw` errors in `26.05`.
- **Hardened systemd defaults**: Services may gain `DynamicUser = true`, `ProtectSystem = "strict"`, or changed `StateDirectory` ownership, breaking custom `preStart` scripts or bind mounts that assumed `root` or writable `/var`.
- **Firewall and networking defaults**: Changes to `networking.nftables`, `systemd-networkd`, or `services.resolved` defaults can alter DNS or packet-filtering behavior on upgrade.

### 2. Stateful services and database major bumps

Never rely on default package versions for stateful databases.

> [!CAUTION]
> If `26.05` bumps the default `services.postgresql.package` (or `services.mysql`, `services.redis`/`valkey`, `services.prometheus`, or `services.grafana`) to a new major version and you did not pin `package = pkgs.postgresql_16;` explicitly, `nixos-rebuild switch` will fail to start the database against the old on-disk data directory—or worse, require an emergency `pg_upgrade` during an outage.

Always pin `services.postgresql.package` explicitly in your configuration and perform major database upgrades as a deliberate, tested step *separate* from the OS release bump.

### 3. Kernel, bootloader, and `system.stateVersion`

- **Linux kernel**: Check whether the default `linuxPackages` LTS kernel jumped, and verify out-of-tree modules (`zfs`, `nvidia`, `wireguard`, custom DKMS/hardware drivers) build cleanly against it.
- **`system.stateVersion`**: Leave `system.stateVersion` unchanged on existing hosts (see [State version](../03-nixos-host/18-state-version.md)). Only bump it on fresh installs. Raising `system.stateVersion` on a live machine silently changes default data directory paths and UID/GID expectations for stateful services.

## Pre-upgrade verification workflow

Before running `switch` on any production host, run a dry build and diff the closure against `/run/current-system`:

```bash
# 1. Update only nixpkgs to nixos-26.05 in your flake
nix flake update nixpkgs

# 2. Evaluate and build the system closure without activating it
nixos-rebuild build --flake .#edge01

# 3. Inspect package and kernel version deltas (install nvd or use nix store)
nix store diff-closures /run/current-system ./result
# Or with nvd for cleaner grouped output:
# nvd diff /run/current-system ./result
```

Pay close attention to:

- **Evaluation `warnings:` and `assertions:`**: Fix every deprecation warning printed during `nixos-rebuild build` before the *next* release turns it into a removal error.
- **Unexpected major bumps**: Verify `postgresql`, `nginx`, `linux`, `systemd`, and `openssh` versions in `nix store diff-closures` match what you expect from the release notes.
- **ESP / `/boot` free space**: Kernel + initrd upgrades add new boot entries; confirm `/boot` will not fill up mid-switch (see [Boot partition full](../03-nixos-host/19-boot-partition-full.md)).

For multi-node or critical hosts, run your service suite in a VM first using [nixosTest mastery](06-nixos-test-mastery.md) or `nixos-rebuild build-vm --flake .#edge01`, and follow the staged rollout checklist in [Upgrade planning](10-upgrade-planning.md).

## Failure-mode analysis

| Failure mode | Cause | Prevention & recovery |
| :--- | :--- | :--- |
| PostgreSQL fails on `switch` with incompatible data directory | Unpinned `services.postgresql.package` followed the release default bump | Pin `services.postgresql.package`; roll back generation (`nixos-rebuild switch --rollback`), then run a planned `pg_upgrade` |
| `error: The option ... can no longer be used` | Deprecated option from prior release was removed in `26.05` | Search `rl-2605` release notes for the replacement option; fix evaluation warnings during `25.11` |
| `/boot` runs out of space during `switch` | Old generations' kernels/initrds filled the EFI System Partition | Run `sudo nix-collect-garbage --delete-older-than 14d` and `sudo /run/current-system/bin/switch-to-configuration boot` before upgrading |
| Service loses access to state files after upgrade | `system.stateVersion` was bumped on an existing host, or `DynamicUser` was enabled upstream | Restore original `system.stateVersion`; check `systemd` unit `StateDirectory` and permissions in release notes |
