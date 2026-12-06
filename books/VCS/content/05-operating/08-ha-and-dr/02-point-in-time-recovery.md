---
title: Point-in-Time Recovery
---

# Point-in-Time Recovery

Daily backups limit data loss to 24 hours, which is unacceptable when a destructive incident—an accidental `DROP TABLE`, a bad database migration, or a malicious `git push --force` across 50 repositories—occurs at 16:00. **Point-in-Time Recovery (PITR)** lets operators rewind state to a specific second just before the incident. Achieving true PITR in a Git forge requires combining continuous PostgreSQL WAL archiving with Git reflog retention and delayed object pruning.

## PostgreSQL Continuous WAL Archiving

PostgreSQL records every data modification in its Write-Ahead Log (WAL) before applying it to heap files. By shipping completed 16 MB WAL segments continuously to object storage (via `pgBackRest` or `WAL-G`), you can replay transactions from the last base backup up to any exact timestamp or transaction ID.

```ini
# /etc/pgbackrest/pgbackrest.conf
[forge-prod]
pg1-path=/var/lib/postgresql/16/main

[global]
repo1-type=s3
repo1-s3-bucket=forge-wal-archive
repo1-s3-region=us-east-1
repo1-path=/pgbackrest
repo1-cipher-type=aes-256-cbc
repo1-cipher-pass=<managed-via-kms>
repo1-retention-full=4
archive-async=y
process-max=4
```

Enable archiving in `postgresql.conf`:

```ini
wal_level = replica
archive_mode = on
archive_command = 'pgbackrest --stanza=forge-prod archive-push %p'
archive_timeout = 60
```

Setting `archive_timeout = 60` forces PostgreSQL to switch and ship a WAL segment at least once per minute even during low traffic, bounding your database RPO to 60 seconds.

To restore the database to `2026-12-04 15:42:10 UTC` (immediately before a bad migration):

```bash
systemctl stop postgresql
pgbackrest --stanza=forge-prod \
  --type=time \
  --target="2026-12-04 15:42:10+00" \
  --target-action=promote \
  --delta restore
systemctl start postgresql
```

## Git Repository PITR: Bare Reflogs and Quarantine

Unlike PostgreSQL, **bare Git repositories disable reflogs by default** (`core.logAllRefUpdates = false`). If an engineer or compromised token force-pushes `main` or deletes a release branch on the server, there is no server-side reflog to inspect unless you explicitly enable it.

### Enabling Server-Side Reflogs

Configure `core.logAllRefUpdates = always` in `/etc/gitconfig` (or per-repository) and set conservative expiration windows so reflogs and unreachable objects survive long enough for incident detection:

```bash
git config --system core.logAllRefUpdates always
git config --system gc.reflogExpire "90 days"
git config --system gc.reflogExpireUnreachable "30 days"
git config --system gc.pruneExpire "14 days"
```

> [!TIP]
> With `core.logAllRefUpdates = always` and `gc.pruneExpire = 14 days`, recovering from an accidental `git push --force` takes seconds and does not require restoring the entire forge.

### Recovering a Force-Pushed Branch on the Server

Inspect the bare repository's reflog and atomically rewind the branch with `git update-ref`:

```bash
# 1. Inspect recent ref updates on refs/heads/main
git -C /var/git/repos/org/core.git reflog show refs/heads/main -n 5

# Example output:
# a1b2c3d refs/heads/main@{0}: push (forced-update)
# 9f8e7d6 refs/heads/main@{1}: push

# 2. Verify the previous commit object is intact
git -C /var/git/repos/org/core.git cat-file -t 9f8e7d6

# 3. Rewind refs/heads/main atomically (guarded by expected current OID)
git -C /var/git/repos/org/core.git update-ref refs/heads/main 9f8e7d6 a1b2c3d
```

### Handling Mass Repository Deletion or Corruption

Reflogs cannot save a repository if its entire directory is `rm -rf`'d or encrypted on disk. Combine two defenses:

1. **Application-Level Soft Delete**: Configure your forge to rename deleted repositories into a `+deleted/` quarantine namespace for 7–14 days before running `rm -rf`.
2. **Frequent CoW Snapshots**: Take ZFS/EBS snapshots every 15 minutes (keeping 24 hours of snapshots) so you can roll back individual repository directories to the exact 15-minute window matching your PostgreSQL PITR target.

## Reconciling DB-to-Git Skew After PITR

When you rewind PostgreSQL to `T0` and restore Git from a snapshot at `T0 + 5m`, two discrepancies can appear:

- **Extra Commits in Git**: Branches or tags pushed between `T0` and `T0 + 5m` exist on disk, while the database thinks those branches are still at their `T0` OIDs. Most forges reconcile this safely via a background repository sync/cache-invalidation job (`git fsck` + re-indexing branch heads).
- **Missing Commits in Git** (if Git is older than DB): The database references a merge commit or MR head OID that does not exist on disk. Always align your PITR target so the restored Git snapshot is **at or slightly ahead of** the restored database timestamp, or replay missing pushes from developer/CI mirrors if available.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Production Mitigation |
| :--- | :--- | :--- |
| **Missing Server Reflog After Force-Push** | Bare repositories default to `core.logAllRefUpdates = false` | Set `core.logAllRefUpdates = always` in `/etc/gitconfig` and monitor `gc.pruneExpire` |
| **Broken WAL Chain Blocks DB PITR** | `archive_command` failed silently or an old WAL segment was deleted prematurely | Alert on `pg_stat_archiver.failed_count > 0` and enforce `pgBackRest` retention policies |
| **`gc --prune=now` Destroys Unreachable Objects** | Aggressive manual GC ran after an accidental force-push | Never run `git gc --prune=now` in production; enforce a minimum `14 days` prune grace period |
| **DB References Missing Git Commits** | DB restored to `T0 + 5m` while Git snapshot is from `T0` | Always restore DB to a timestamp *earlier than or equal to* the Git snapshot timestamp |
