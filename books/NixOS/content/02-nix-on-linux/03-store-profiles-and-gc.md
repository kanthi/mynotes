---
title: Store, profiles, and GC on Linux
---

# Store, profiles, and GC on Linux

Every package, library, configuration file, and build artifact managed by Nix lives in `/nix/store`, indexed by `/nix/var/nix/db/db.sqlite`, and exposed to users through atomic symlink trees called profiles. Understanding how store paths, profiles, GC roots, and garbage collection interact prevents disk exhaustion and keeps rollbacks reliable.

## Anatomy of `/nix` on a Linux host

A multi-user Nix installation creates four core directories under `/nix`:

```text
/nix/
├── store/                  # Immutable, content-addressed packages (<hash>-<name>)
└── var/nix/
    ├── db/db.sqlite        # SQLite metadata: references, valid paths, NAR hashes
    ├── profiles/           # System-wide and per-user generation symlinks
    └── gcroots/            # Symlinks marking store paths as live (protected from GC)
```

In multi-user mode, `/nix/store` has sticky permissions (`1775`, `root:nixbld`), and files inside each store path are read-only (`0444` or `0555`). Unprivileged users never write directly to `/nix/store`; `nix-daemon` performs all builds, substitutions, and deletions on their behalf.

> [!CAUTION]
> Never delete directories inside `/nix/store` manually with `rm -rf`. Removing a store path without updating `/nix/var/nix/db/db.sqlite` leaves dangling references in the database and breaks subsequent builds. Always use `nix store gc` or `nix store delete`.

## Profiles and atomic generations

A profile is a versioned symlink farm that merges chosen store paths into a single `bin/`, `lib/`, and `share/` tree. Modern Nix places user profiles under XDG state directories while maintaining `~/.nix-profile` for compatibility:

```text
~/.nix-profile
  -> ~/.local/state/nix/profiles/profile
  -> profile-4-link
  -> /nix/store/k9m2...-user-environment
```

Each change to a profile creates a new numbered generation (`profile-5-link`) and atomically swaps the `profile` symlink with `renameat2`/`rename(2)`. Running processes continue using their open file descriptors to the previous generation, while new commands immediately resolve the updated binaries.

### Managing user profiles with `nix profile`

The modern `nix profile` subcommands manage imperative user packages without editing global `/usr`:

```bash
# Install packages into the user profile
nix profile install nixpkgs#ripgrep nixpkgs#jq

# List installed packages, store paths, and flake references
nix profile list

# Upgrade all packages (or a single named entry)
nix profile upgrade --all

# Inspect generation history and roll back one generation
nix profile history
nix profile rollback
```

To remove a package, pass its index or name shown by `nix profile list`:

```bash
nix profile remove jq
```

> [!TIP]
> Reserve `nix profile install` for personal CLI utilities you want everywhere. Project-specific compilers and libraries belong in a repository's `flake.nix` `devShell` (see [Daily CLI, flakes, and devShells](04-daily-cli-and-devshells.md)) so they do not drift across machines.

## GC roots: what keeps a store path alive

Nix garbage collection uses mark-and-sweep reachability. A store path is **live** if it is reachable in the dependency graph from any symlink under `/nix/var/nix/gcroots/`.

Common GC root sources on a Linux workstation:

1. **Active and historical profile generations** under `/nix/var/nix/profiles/` and `~/.local/state/nix/profiles/`.
2. **Build output symlinks** (`./result`) created by `nix build` or `nix-build`. Nix registers a symlink in `/nix/var/nix/gcroots/auto/` pointing back to your `./result` link.
3. **Indirect roots** created by `nix-direnv` (`.direnv/`) or `nix develop --profile` to cache project `devShell`s against garbage collection.
4. **Running processes**: `nix-daemon` scans `/proc/*/maps`, `/proc/*/fd`, and `/proc/*/exe` during GC so binaries currently executing are not deleted mid-run.

To trace exactly why a store path cannot be garbage-collected, query its roots and closure size:

```bash
# Find every GC root keeping a specific store path alive
nix-store --query --roots /nix/store/...-ripgrep-14.1.1

# Print human-readable closure size (self and total transitive dependencies)
nix path-info -rsSh ~/.nix-profile
```

## Garbage collection and store optimization

Garbage collection only deletes store paths that are unreachable from all GC roots. Running `nix store gc` while keeping 50 old profile generations or dozens of `./result` symlinks will reclaim very little space.

### Reclaiming space safely

Delete old profile generations first, then run garbage collection:

```bash
# Drop user profile generations older than 14 days
nix profile wipe-history --older-than 14d

# Remove unreachable store paths
nix store gc
```

For a complete sweep across both your user profile and the system default profile (where `nix` itself is updated), run `nix-collect-garbage` as both user and `root`:

```bash
# Clean user generations and run GC
nix-collect-garbage --delete-older-than 14d

# Clean root/system generations (e.g. /nix/var/nix/profiles/default)
sudo nix-collect-garbage --delete-older-than 14d
```

### Deduplicating identical files

Across multiple generations of `nixpkgs`, thousands of files (headers, locale data, scripts) are byte-for-byte identical across different store paths. Hard-linking identical files under `/nix/store/.links` typically reclaims 15–30% of `/nix/store` disk usage:

```bash
# One-time deduplication pass
nix store optimise
```

To automate deduplication and disk-pressure GC in `/etc/nix/nix.custom.conf` (or `/etc/nix/nix.conf`):

```text
# Hard-link identical files automatically on new store writes
auto-optimise-store = true

# Trigger GC automatically when free space drops below 5 GiB,
# stopping once 20 GiB is free
min-free = 5368709120
max-free = 21474836480
```

Restart `nix-daemon.service` after updating `nix.conf`.

## Common failure modes

### `/nix/store` stays large after running `nix store gc`

When `nix store gc` frees almost nothing, stale indirect GC roots are usually holding old closures alive. List all indirect roots and their targets:

```bash
ls -la /nix/var/nix/gcroots/auto/
```

Remove obsolete `./result` symlinks (or stale `.direnv/` directories in archived repositories) and rerun `nix store gc`. Also verify whether `root` holds old generations in `/nix/var/nix/profiles/default` that an unprivileged `nix-collect-garbage -d` cannot remove.

### `No space left on device` during a large build

If a build fills the filesystem before `min-free` triggers, run a bounded GC pass or remove build artifacts first:

```bash
# Delete unreachable paths up to a target freed byte count (e.g., 10 GiB)
nix store gc --max 10737418240
```

If `/nix` shares `/` with `/var/log` and `/home`, consider placing `/nix` on a dedicated partition or Btrfs subvolume with a quota, or monitoring `df -h /nix` via a systemd timer.

### `error: profile '...' is incompatible with 'nix profile'`

Users migrating from classic `nix-env -i` to `nix profile install` encounter a manifest format mismatch (`manifest.nix` vs `manifest.json`). Either migrate the existing profile with `nix profile list` (modern Nix converts or reports the legacy manifest) or remove legacy `nix-env` entries with `nix-env -e '.*'` before using `nix profile install`.

## Removing a Nix installation

Uninstalling Nix is a platform-specific administrative change, not just deleting `/nix`. A multi-user install may also have daemon services, build users, shell initialization, launchd configuration, and—on macOS—an APFS store volume. Follow the uninstall procedure for the exact installation method and operating-system version, and review each system-level change before applying it. Removing the store deletes every package and development environment in it; preserve any files or configuration that are not reproducible before proceeding. On modern macOS, an empty `/nix` mount point after removing the store can be expected because the operating system manages root-level mount points.

Reference: [Nix manual: uninstalling Nix](https://nix.dev/manual/nix/2.25/installation/uninstall.html).

