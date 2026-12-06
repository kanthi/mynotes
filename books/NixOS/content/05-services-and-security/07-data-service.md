---
title: A data service pattern
---

# A data service pattern

Stateless web applications can be replaced wholesale on every `nixos-rebuild switch`, because their entire runtime state lives in `/nix/store` and ephemeral `/run` directories. Stateful data services—PostgreSQL, Valkey/Redis, ClickHouse, or object stores—split across two worlds: immutable binaries, extensions, and configuration in `/nix/store`, and mutable on-disk data directories in `/var/lib`. Production data service modules on NixOS must keep those two layers decoupled so package updates never corrupt data formats, backups are automated and testable, and local access uses Unix sockets with peer authentication instead of static passwords.

## Declarative PostgreSQL configuration

PostgreSQL on NixOS (`services.postgresql`) demonstrates every core principle of the data service pattern: pin the major engine version explicitly, bundle extensions declaratively in the engine closure, prefer peer authentication over `/run/postgresql`, and tune memory and WAL settings in Nix.

```nix
{ config, pkgs, ... }:
{
  services.postgresql = {
    enable = true;

    # Always pin the major version explicitly to prevent accidental major bumps
    # across nixpkgs channel or flake updates
    package = pkgs.postgresql_17;

    # Extensions are compiled against the exact PostgreSQL derivation
    extensions = ps: with ps; [
      pgvector
      pg_stat_statements
    ];

    ensureDatabases = [ "appdb" ];
    ensureUsers = [
      {
        name = "appuser";
        ensureDBOwnership = true;
      }
      {
        name = "backup_ro";
        ensureClauses = {
          login = true;
        };
      }
    ];

    # Peer auth over Unix socket for local systemd units; SCRAM-SHA-256 for any TCP
    authentication = pkgs.lib.mkOverride 10 ''
      # TYPE  DATABASE        USER            ADDRESS                 METHOD
      local   all             postgres                                peer
      local   sameuser        all                                     peer
      host    all             all             127.0.0.1/32            scram-sha-256
      host    all             all             ::1/128                 scram-sha-256
    '';

    settings = {
      listen_addresses = "127.0.0.1";
      port = 5432;
      max_connections = 200;

      # Memory tuning (example for a 16 GiB RAM host)
      shared_buffers = "4GB";
      effective_cache_size = "12GB";
      work_mem = "16MB";
      maintenance_work_mem = "512MB";

      # WAL and observability
      wal_level = "replica";
      max_wal_size = "4GB";
      checkpoint_completion_target = 0.9;
      shared_preload_libraries = "pg_stat_statements";
      log_min_duration_statement = 250;
    };
  };

  # Protect PostgreSQL from the kernel OOM killer under memory pressure
  systemd.services.postgresql.serviceConfig.OOMScoreAdjust = -900;
}
```

> [!IMPORTANT]
> When an application service runs as `User = "appuser"` on the same NixOS host, peer authentication lets it connect to `postgresql:///appdb?host=/run/postgresql` with zero database passwords on disk. Only enable TCP `scram-sha-256` when remote clients or containers must connect over the network.

## Storage layout and lifecycle hooks

Data directories must survive OS reinstalls, rollbacks, and disk-space pressure from `/nix/store` builds:

- **Dedicated mount or dataset**: Mount `/var/lib/postgresql` on its own volume or ZFS/Btrfs dataset. On ZFS, set `recordsize=8K` (matching PostgreSQL's 8 KiB pages), `compression=lz4`, and `atime=off`. On Btrfs, avoid copy-on-write fragmentation on active WAL/heap files or use `ext4`/`xfs` for predictable IOPS.
- **Idempotent schema initialization**: `services.postgresql.initialScript` runs **only** when `PGDATA` is initialized for the very first time (`initdb`). Never rely on `initialScript` to apply schema changes to an existing cluster; run application migrations (such as `sqlx migrate run` or `alembic upgrade head`) in an `ExecStartPre` or dedicated oneshot systemd unit ordered `After = [ "postgresql.service" ]`.

## Automated backups and PITR

Logical dumps (`services.postgresqlBackup`) are simple to restore across major versions, while continuous WAL archiving (`pgbackrest` or `wal-g`) provides Point-in-Time Recovery (PITR) for large databases.

```nix
{ ... }:
{
  services.postgresqlBackup = {
    enable = true;
    databases = [ "appdb" ];
    location = "/var/backup/postgresql";
    startAt = "*-*-* 02:15:00";
    compression = "zstd";
    pgdumpOptions = "--format=custom --no-owner";
  };
}
```

Pair local dumps with an off-host backup tool (such as `services.restic.backups`) that snapshots `/var/backup/postgresql` after the dump timer finishes.

## Safe major version upgrades

Unlike minor patch updates (`17.1` -> `17.2`), bumping `services.postgresql.package` from `postgresql_16` to `postgresql_17` changes the on-disk catalog format. `postgresql.service` will refuse to start against an older `PGDATA` directory.

Perform major upgrades explicitly with `pg_upgrade` using a temporary Nix shell containing both the old and new server binaries:

```bash
# 1. Stop writers and PostgreSQL
sudo systemctl stop myapp.service postgresql.service

# 2. Initialize the new data directory with the target major version
sudo -u postgres mkdir -p /var/lib/postgresql/17
sudo -u postgres $(nix build --no-link --print-out-paths nixpkgs#postgresql_17)/bin/initdb -D /var/lib/postgresql/17

# 3. Run pg_upgrade --check before touching production data
sudo -u postgres $(nix build --no-link --print-out-paths nixpkgs#postgresql_17)/bin/pg_upgrade \
  --old-bindir=$(nix build --no-link --print-out-paths nixpkgs#postgresql_16)/bin \
  --new-bindir=$(nix build --no-link --print-out-paths nixpkgs#postgresql_17)/bin \
  --old-datadir=/var/lib/postgresql/16 \
  --new-datadir=/var/lib/postgresql/17 \
  --link --check
```

Once `--check` passes, re-run without `--check`, switch `services.postgresql.package = pkgs.postgresql_17;` in your NixOS configuration, run `nixos-rebuild switch`, and execute `vacuumdb --all --analyze-in-stages`.

## Operational verification

```bash
# Confirm PostgreSQL socket readiness and active version
pg_isready -h /run/postgresql
sudo -u postgres psql -c "SELECT version();"

# Verify declared extensions and database ownership
sudo -u postgres psql -d appdb -c "\dx"
sudo -u postgres psql -c "\l+"

# Inspect systemd cgroup memory usage and OOM score
systemctl show postgresql.service -p MainPID,MemoryCurrent,OOMScoreAdjust
cat /proc/$(systemctl show -p MainPID --value postgresql.service)/oom_score_adj

# Test backup integrity by listing archive contents
pg_restore --list /var/backup/postgresql/appdb.custom | head -n 20
```

## Failure-mode analysis

1. **Unpinned major version bump on flake update**: Leaving `services.postgresql.package` unset lets NixOS default to `pkgs.postgresql`, which advances across NixOS releases (for example, 24.11 to 25.05/25.11). A `nixos-rebuild switch` then fails mid-activation when the new binary rejects the old `PGDATA` format. Always pin `package = pkgs.postgresql_17;` explicitly.
2. **Broken `ensureUsers` / `initialScript` assumptions**: `ensureUsers` and `ensureDatabases` run on every `postgresql.service` start, whereas `initialScript` runs only on an empty `PGDATA`. Putting `CREATE EXTENSION` or role grants inside `initialScript` means existing databases never receive them.
3. **OOM kill during memory spike**: Without `OOMScoreAdjust = -900`, the Linux OOM killer scores PostgreSQL's large `shared_buffers` process as the top candidate during a memory spike, triggering an unclean shutdown and slow crash recovery.
4. **Unverified backup rot**: A misconfigured `pg_dump` permission or full `/var/backup` disk can leave empty files while the timer exits or goes unnoticed. Monitor `systemctl status postgresqlBackup-*.service` and periodically run `pg_restore` into an ephemeral test instance.

For filesystem mount options and `stateVersion` interactions, see [filesystems](../03-nixos-host/11-filesystems.md) and [state version](../03-nixos-host/18-state-version.md). For exporting PostgreSQL metrics to Prometheus, see [observability](10-observability.md).

## Small Git hosting on NixOS

A single-user Git host does not always need a full forge. A restricted SSH account with Git's built-in `git-shell` can serve bare repositories, while cgit can provide a read-only web view. Keep repository storage owned by the service account, publish only the intended SSH and HTTPS endpoints, and make backup and restore of bare repositories part of the service declaration. Choose Gitea or GitLab when you need accounts, issues, pull requests, or a richer web workflow; the minimal SSH-plus-cgit design is intentionally narrower. Example: [a small Git server on NixOS](https://terinstock.com/post/2021/01/Setting-up-a-git-server-on-NixOS/).

## Media services and remote storage

A media service such as Plex combines a long-running daemon with mutable metadata, media files, and possibly remote object storage mounted through a filesystem layer. Keep the application database on reliable local storage, treat remote mounts as a dependency that can disappear, and make service startup ordering reflect mount readiness. If a reverse proxy exposes the UI, terminate TLS at the proxy and restrict direct access to the backend. Back up service metadata separately from replaceable media; a media library can often be re-indexed, while watch state and configuration may not be recoverable. Example deployment: [Plex on NixOS with remote storage and Nginx](https://arne.me/blog/plex-on-nixos).
