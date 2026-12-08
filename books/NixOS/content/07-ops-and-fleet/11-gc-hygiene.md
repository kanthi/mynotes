---
title: GC and store hygiene
---

# GC and store hygiene

`/nix/store` is append-only during normal operation: every `nixos-rebuild`, `nix develop`, and `nix build` adds new store paths without removing old ones. Over weeks of updates, kernels, LLVM toolchains, browser builds, and container layers accumulate until root filesystems or `/boot` partitions fill up. Nix garbage collection (`nix store gc`) deletes unreferenced paths safely, but only if you understand what keeps a path alive.

## How Reachability and GC Roots Work

Nix never deletes a store path that is reachable from a **garbage collector root** (GC root). Reachability is transitive: if a root points to `/nix/store/...-nixos-system-host`, every runtime dependency in that system's closure—`systemd`, `glibc`, the kernel, and every configured service—is protected from collection.

All active roots live under `/nix/var/nix/gcroots/` and `/nix/var/nix/profiles/`:

| Root Location | What Creates It | When It Expires |
| :--- | :--- | :--- |
| `/nix/var/nix/profiles/system-*-link` | `nixos-rebuild switch` / `boot` | Until you delete old system generations |
| `/nix/var/nix/gcroots/booted-system` | NixOS stage-2 init on boot | Until the next reboot |
| `/nix/var/nix/gcroots/current-system` | NixOS activation script | Until the next `switch` |
| `/nix/var/nix/gcroots/auto/*` | `nix build` (`./result` symlinks), `nix-direnv` | Until the target symlink is deleted or moved |
| `/proc/*/fd` and `/proc/*/maps` | Running processes holding open store files | Until the process exits or restarts |

> [!IMPORTANT]
> Deleting a `./result` symlink in your home directory removes its protection immediately because `/nix/var/nix/gcroots/auto/` holds a symlink pointing back to `./result`. Once `./result` is gone, the target becomes a dangling link and `nix store gc` reclaims the store path.

## Declarative GC and Store Optimisation on NixOS

Production NixOS hosts should run scheduled garbage collection and store deduplication declaratively via `nix.gc` and `nix.optimise`:

```nix
{
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 14d";
  };

  # Hard-link identical files across /nix/store paths
  nix.optimise = {
    automatic = true;
    dates = [ "03:45" ];
  };

  nix.settings = {
    # Deduplicate new store paths as they are written
    auto-optimise-store = true;

    # Trigger emergency GC during builds if free space drops below 2 GiB
    # and collect until 8 GiB are free
    min-free = 2 * 1024 * 1024 * 1024;
    max-free = 8 * 1024 * 1024 * 1024;
  };
}
```

### Generation Retention vs. Rollback Safety

`--delete-older-than 14d` removes system and user profile generations older than 14 days while always keeping the currently active generation and `/run/booted-system`. For critical servers where a bug might surface weeks later, keep `30d` or manage boot loader entries explicitly:

```nix
{
  boot.loader.systemd-boot.configurationLimit = 10;
  # Or for GRUB:
  # boot.loader.grub.configurationLimit = 10;
}
```

Setting `configurationLimit` prevents `/boot` (typically a small 512 MiB–1 GiB FAT32 EFI System Partition) from filling up with old kernels and initrds even when `/` has plenty of space (see [Boot partition full](../03-nixos-host/19-boot-partition-full.md)).

### Scheduled Cleanup with `programs.nh.clean`

Raw `nix.gc.options = "--delete-older-than 14d"` has a subtle edge case on infrequently updated hosts: if you rebuild a machine after 15 days of uptime, every older generation exceeds the 14-day cutoff and gets deleted, leaving only the current generation. `nh` solves this by combining age-based retention (`--keep-since`) with a minimum count floor (`--keep`), while also sweeping ephemeral `./result` symlinks and `.direnv/` caches under `/nix/var/nix/gcroots/auto/`:

```nix
{
  programs.nh = {
    enable = true;
    clean = {
      enable = true;
      dates = "weekly";
      # Keep generations from the last 14 days AND at least the 5 newest ones
      extraArgs = "--keep-since 14d --keep 5 --optimise";
    };
  };

  # Do not set nix.gc.automatic = true alongside programs.nh.clean.enable
  nix.gc.automatic = false;
}
```

> [!WARNING]
> NixOS checks whether both `programs.nh.clean.enable` and `nix.gc.automatic` are enabled and prints a module evaluation warning if they are. Choose one scheduler per host (`nh-clean.timer` or `nix-gc.timer`), not both.

For the full `nh` CLI workflow (`nh os`, `nh home`, `nh search`), `gcroots` flags (`--no-gcroots`, `--no-direnv`, `--keep-one`), and layered base-vs-host retention patterns, see [nh: unified NixOS CLI and cleanup](18-nh-nix-helper.md).

## Surgical Store Inspection and Cleanup

When disk usage spikes unexpectedly, inspect what is consuming space and which GC roots are pinning it before running a blind `nix-collect-garbage -d`.

### Finding the Largest Paths in a Closure

```bash
# List all paths in the current system closure sorted by closure size
nix path-info -Shr /run/current-system | sort -h | tail -n 20

# Check the total closure size of the running system
nix path-info -Sh /run/current-system
```

### Tracing What Pins a Store Path

If `nix store gc` refuses to free a multi-gigabyte derivation, query its roots:

```bash
# Show every GC root keeping a specific store path alive
nix-store --query --roots /nix/store/xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx-llvm-19.1.0
```

Common culprits on developer machines include forgotten `./result` symlinks in `/tmp` or project folders, and `.direnv/` caches created by `nix-direnv`.

### Manual Cleanup Sequence

```bash
# 1. Remove dangling result symlinks you no longer need
find ~ -maxdepth 4 -name 'result*' -type l -delete

# 2. Delete old system generations older than 7 days
sudo nix-env --profile /nix/var/nix/profiles/system --delete-generations +5

# 3. Run the garbage collector
sudo nix store gc

# 4. Reclaim space from duplicate files in /nix/store
sudo nix store optimise
```

> [!WARNING]
> Running `sudo nix-collect-garbage -d` deletes **every** previous system generation except the current one (and `/run/booted-system`). After running `-d`, you cannot roll back via the boot menu if a newly switched configuration proves unstable. Prefer `--delete-older-than 7d` or `--delete-generations +5` (keep last 5).

## Recovering from a 100% Full Root Filesystem

When `/` reaches 100% capacity, `nix store gc` itself can fail because SQLite (`/nix/var/nix/db/db.sqlite`) needs temporary journal space to commit deletions.

```bash
# 1. Free a few megabytes immediately by rotating systemd journals
sudo journalctl --vacuum-size=50M

# 2. Delete old system generations (keep the latest 2)
sudo nix-env --profile /nix/var/nix/profiles/system --delete-generations +2

# 3. Run GC now that SQLite has room for its journal
sudo nix store gc
```

## Failure Modes and Trade-offs

- **`auto-optimise-store` on ZFS or Btrfs**: Hard-linking identical files in `/nix/store` saves space on `ext4` and `xfs`, but on copy-on-write filesystems with transparent compression (`zstd`) or deduplication, excessive hard-linking can increase metadata overhead or hit inode limits on small partitions. Benchmark before enabling on high-churn build servers.
- **Orphaned user profiles**: `sudo nix-collect-garbage -d` only purges `/nix/var/nix/profiles/system` and root's profile; per-user profiles under `/nix/var/nix/profiles/per-user/<user>/` and `~/.local/state/nix/profiles/` remain pinned until collected as that user (`nix profile wipe-history --older-than 14d`).
- **Stale `nix-direnv` roots**: Every project with `use flake` leaves a GC root under `.direnv/flake-inputs/` pinning an entire `nixpkgs` evaluation and toolchain. Periodically prune `.direnv` directories in archived repositories.
