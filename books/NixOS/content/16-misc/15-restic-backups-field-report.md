# Restic backups: a field report and the NixOS mapping

Restic provides content-addressed, deduplicated, and encrypted backups with native NixOS module support via `services.restic.backups.<name>`. In production, the reliability of a Restic deployment depends less on the backup timer itself and more on credential isolation, repository permissions (append-only enforcement), database consistency hooks, and automated restore verification.

## Mapping Restic concepts to NixOS options

Each attribute set under `services.restic.backups` generates a `systemd` service (`restic-backups-<name>.service`), an optional timer (`restic-backups-<name>.timer`), and a convenience wrapper binary in `/run/current-system/sw/bin/restic-<name>` that inherits the exact repository URL, password, and environment variables of that job.

| Operational concern | NixOS option | Production guidance |
| :--- | :--- | :--- |
| Repository encryption key | `passwordFile` | Path to a runtime secret (`sops-nix` or `agenix`), never in `/nix/store`. |
| Backend credentials | `environmentFile` | File containing `AWS_ACCESS_KEY_ID`, `B2_ACCOUNT_KEY`, or `RESTIC_REST_USERNAME`. |
| Snapshot schedule | `timerConfig` | Set `Persistent = true` and `RandomizedDelaySec = "15m"` to avoid thundering herds. |
| Retention policy | `pruneOpts` | Omit on append-only clients; run `forget --prune` from a separate trusted admin host. |
| Pre-backup consistency | `backupPrepareCommand` | Dump PostgreSQL/SQLite or freeze/snapshot filesystems before Restic reads. |
| Post-backup cleanup | `backupCleanupCommand` | Runs even on failure (`ExecStopPost` semantics); remove temporary dumps here. |

## Production NixOS module example

The following configuration backs up application state to an S3-compatible or `rest-server` endpoint, uses `sops-nix` for secrets, dumps PostgreSQL consistently before snapshotting, and caps CPU/IO impact.

```nix
# modules/restic-backup.nix
{ config, pkgs, ... }:
{
  # Secrets decrypted at activation to /run/secrets (tmpfs)
  sops.secrets."restic/password" = { };
  sops.secrets."restic/env" = { };

  services.restic.backups.primary = {
    initialize = true;
    repository = "s3:https://s3.example.internal/nixos-prod-backups/app-node-01";
    passwordFile = config.sops.secrets."restic/password".path;
    environmentFile = config.sops.secrets."restic/env".path;

    paths = [
      "/var/lib/postgresql/backups"
      "/var/lib/myapp"
      "/etc/nixos"
    ];

    exclude = [
      "/var/lib/myapp/cache"
      "*.tmp"
      "*.sock"
    ];

    extraBackupArgs = [
      "--exclude-caches"
      "--one-file-system"
      "--tag=automated"
    ];

    # Consistent database dump before Restic scans the filesystem
    backupPrepareCommand = ''
      mkdir -p /var/lib/postgresql/backups
      ${pkgs.util-linux}/bin/runuser -u postgres -- \
        ${config.services.postgresql.package}/bin/pg_dumpall --clean \
        > /var/lib/postgresql/backups/cluster.sql
    '';

    # Runs even if the backup fails so stale dumps do not accumulate
    backupCleanupCommand = ''
      rm -f /var/lib/postgresql/backups/cluster.sql
    '';

    timerConfig = {
      OnCalendar = "02:30";
      RandomizedDelaySec = "20m";
      Persistent = true;
    };

    # Only enable pruneOpts if the repository credentials permit deletion
    pruneOpts = [
      "--keep-daily 7"
      "--keep-weekly 4"
      "--keep-monthly 6"
    ];
  };

  # Bound resource consumption on shared application hosts
  systemd.services.restic-backups-primary.serviceConfig = {
    Nice = 10;
    IOSchedulingClass = "idle";
    MemoryMax = "1G";
    Environment = [ "GOMAXPROCS=2" ];
  };
}
```

For secret provisioning details, see [The Secrets Problem](../05-services-and-security/01-secrets-problem.md) and [sops-nix](../05-services-and-security/02-sops-nix.md).

> [!IMPORTANT]
> Never store `RESTIC_PASSWORD` or S3 keys in `extraOptions` or inline strings in `.nix` files. Everything evaluated into the Nix derivation is world-readable inside `/nix/store`.

## Append-only repositories for ransomware defense

If an attacker gains root on an application server and that server holds delete-capable S3 or SFTP credentials, they can run `restic forget --prune` or delete the bucket directly.

To isolate backup history from host compromise:

1. Serve backups via `services.restic.server` (`rest-server`) on a dedicated backup host with `appendOnly = true` (or use S3 Object Lock in Governance/Compliance mode).
2. On the client hosts, remove `pruneOpts` entirely so clients only execute `restic backup`.
3. Run `restic forget --prune` and `restic check` from the backup host itself using local filesystem access, completely decoupled from client credentials.

```nix
# On the dedicated backup server
services.restic.server = {
  enable = true;
  dataDir = "/srv/restic-repos";
  listenAddress = "10.10.0.50:8000";
  appendOnly = true;
  privateRepos = true;
};
```

## Using the generated wrapper for operations and restores

Because NixOS generates a pre-configured wrapper script for each backup job, you do not need to manually export environment variables or pass `--password-file` during an incident:

```bash
# List all snapshots for the 'primary' job
sudo restic-primary snapshots

# Inspect files inside the latest snapshot
sudo restic-primary ls latest /var/lib/myapp

# Verify repository integrity (read 5% of pack files)
sudo restic-primary check --read-data-subset=5%

# Restore a directory to a staging path for verification
sudo restic-primary restore latest \
  --target /tmp/restore-test \
  --include /var/lib/postgresql/backups/cluster.sql
```

## Failure modes and operational traps

### Stale lock files after OOM or power loss

If `restic-backups-primary.service` is killed by the OOM killer during a `prune` or `check` operation, Restic leaves an exclusive lock file in the repository. Subsequent backup runs fail with `repository is already locked exclusively`.

**Mitigation:** Inspect active processes on all hosts sharing the repository; if no Restic process is running, clear stale locks:

```bash
sudo restic-primary unlock
```

### Root disk exhaustion from `RESTIC_CACHE_DIR`

By default, Restic caches repository index metadata under `/var/cache/restic-backups-<name>` (when `CacheDirectory` is configured by systemd) or `/root/.cache/restic`. For large repositories with millions of files, this cache can grow to several gigabytes and fill a small root partition.

**Mitigation:** Monitor `/var/cache` usage, pass `--cleanup-cache` in `extraBackupArgs`, or bind-mount `/var/cache/restic-backups-primary` onto a larger data volume.

### Unverified or inconsistent database backups

Copying `/var/lib/postgresql` or live SQLite `.db` files while the database is accepting writes produces torn pages and corrupted WAL state that appear valid during `restic backup` but fail to start on restore.

**Mitigation:** Always exclude live database data directories unless backed by an atomic filesystem snapshot (ZFS/Btrfs/LVM) or dump logically via `backupPrepareCommand` (`pg_dumpall`, `sqlite3 ... ".backup ..."`). Schedule automated monthly restore tests into an ephemeral container or VM to validate both the dump and the decryption key.
