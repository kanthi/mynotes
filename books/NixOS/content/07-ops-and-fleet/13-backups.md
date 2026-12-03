---
title: Backup story
---

# Backup story

On NixOS, the operating system itself is disposable: `/nix/store`, `/etc`, and systemd units can be reconstructed deterministically from your Git repository and `flake.lock`. What cannot be reconstructed from Git is mutable state—PostgreSQL data directories, `/var/lib` application state, user home directories, and host identity keys. A NixOS backup strategy backs up only that irreplaceable state, encrypts it client-side, and verifies restores on a schedule.

## Separating Disposable Store Paths from Stateful Data

Before configuring a backup job, classify host directories into three tiers:

| Tier | Examples | Backup Policy |
| :--- | :--- | :--- |
| **Declarative / Reproducible** | `/nix/store`, `/etc`, `/usr`, `/run` | **Never back up.** Rebuilt from your flake. |
| **Ephemeral / Cache** | `/var/cache`, `/tmp`, `**/node_modules`, `.direnv` | **Exclude.** High churn, zero recovery value. |
| **Irreplaceable State** | `/var/lib/postgresql`, `/var/lib/acme`, `/srv`, `/home` | **Back up & encrypt.** Requires consistent snapshots or dumps. |

If your host uses [Impermanence](02-impermanence.md), your persistent mount (such as `/persist`) already isolates Tier 3 state from everything else, making backup path selection trivial.

## Declarative Restic Backups in NixOS

`services.restic.backups` generates systemd services and timers that run encrypted, deduplicated snapshots to S3-compatible object storage, Backblaze B2, SFTP, or `rest-server`.

```nix
{ config, pkgs, ... }:
{
  services.restic.backups.primary = {
    initialize = true;
    repository = "s3:https://s3.us-east-1.amazonaws.com/my-homelab-restic";

    # Encrypted via sops-nix or agenix; never store plaintext in /nix/store
    passwordFile = config.sops.secrets."restic/repo-password".path;
    environmentFile = config.sops.secrets."restic/s3-env".path;

    paths = [
      "/var/lib"
      "/home"
      "/srv"
    ];

    exclude = [
      "/var/lib/docker"
      "/var/lib/systemd/coredump"
      "/home/*/.cache"
      "/home/*/.local/share/Trash"
      "**/.direnv"
    ];

    timerConfig = {
      OnCalendar = "02:30";
      RandomizedDelaySec = "15m";
      Persistent = true;
    };

    pruneOpts = [
      "--keep-daily 7"
      "--keep-weekly 4"
      "--keep-monthly 6"
    ];
  };
}
```

> [!IMPORTANT]
> Never use `builtins.toFile` or string literals in Nix for `passwordFile` or `environmentFile`. Anything evaluated into `/nix/store` is world-readable (`0444`) by every local user and persists across generations. Provision backup credentials via `sops-nix` or `agenix` so they decrypt into `/run/secrets/` with `0400` permissions.

## Consistent Database and Stateful Service Backups

Copying `/var/lib/postgresql` or a live SQLite file while a service writes to disk produces torn pages and corrupted WAL segments. Handle databases with one of two patterns:

### Pattern 1: Pre-Snapshot Logical Dumps

Use `services.postgresqlBackup` (which runs `pg_dumpall` or per-database `pg_dump` to `/var/backup/postgresql` before Restic runs) or `backupPrepareCommand` for SQLite:

```nix
{ config, pkgs, ... }:
{
  services.postgresqlBackup = {
    enable = true;
    location = "/var/backup/postgresql";
    compression = "zstd";
    startAt = "02:00";
  };

  services.restic.backups.primary = {
    # Dump SQLite databases safely using the .backup API before snapshotting
    backupPrepareCommand = ''
      mkdir -p /var/backup/sqlite
      ${pkgs.sqlite}/bin/sqlite3 /var/lib/forgejo/data/forgejo.db \
        ".backup '/var/backup/sqlite/forgejo.db'"
    '';
    backupCleanupCommand = ''
      rm -f /var/backup/sqlite/forgejo.db
    '';
    paths = [
      "/var/backup/postgresql"
      "/var/backup/sqlite"
    ];
    exclude = [
      "/var/lib/postgresql"
    ];
  };
}
```

### Pattern 2: Atomic Filesystem Snapshots (ZFS / Btrfs)

For multi-terabyte datasets where logical dumps are too slow, take a read-only ZFS or Btrfs snapshot inside `backupPrepareCommand`, back up the `.zfs/snapshot/` mount, and destroy the snapshot in `backupCleanupCommand`.

## Verification, Monitoring, and Restore Drills

An unverified backup is a liability. Schedule integrity checks and practice restores regularly:

```bash
# Verify repository metadata and read 5% of packed data blobs
sudo restic-primary check --read-data-subset=5%

# List recent snapshots
sudo restic-primary snapshots

# Restore a single directory to a staging path for verification
sudo restic-primary restore latest --target /tmp/restore-test --include /var/backup/postgresql
```

Notice that NixOS creates a convenience wrapper binary `restic-<name>` (here `restic-primary`) pre-configured with the repository URL, password file, and environment file from your NixOS module.

### Alerting on Silent Timer Failures

If a Restic timer fails at 02:30, nobody notices until a disk dies unless systemd reports the failure. Attach an `OnFailure=` unit or export systemd unit states via Prometheus `node_exporter`:

```nix
{
  systemd.services."restic-backups-primary".unitConfig.OnFailure = "notify-failure@%n.service";
}
```

## Key Management and Failure Modes

- **The bootstrap paradox**: If the Restic repository password and S3 credentials live only inside the host's encrypted `sops-nix` secrets—and the host's age/SSH key is only on the dead disk—you cannot decrypt your backups. Store your Restic repository password and master recovery `age` key in an offline password manager or hardware token separate from the host.
- **Ransomware / accidental `forget --prune`**: Configure object lock (WORM) or append-only credentials on the backup bucket (`rest-server --append-only` or S3 Object Lock) so a compromised host can upload new snapshots but cannot delete historical ones.
- **Stale repository locks**: If a host loses power mid-backup, subsequent runs fail with `repository is already locked`. Inspect active hosts and clear stale locks manually with `sudo restic-primary unlock`.
- **Restic vs. BorgBackup**: `services.borgbackup.jobs` is an equally mature alternative when backing up to an SSH-accessible storage box (`borg+ssh://`) rather than S3 object storage; avoid backing up over FUSE mounts, and always pin the remote Borg version compatibility.
