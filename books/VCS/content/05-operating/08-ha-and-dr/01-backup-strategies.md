---
title: Backup Strategies
---

# Backup Strategies

A resilient backup strategy for a Git forge protects three distinct state tiers—Git repositories, the relational database, and external blob storage—while defending the backups themselves against accidental deletion and ransomware. Relying on a single `tar` cron job over live repository directories risks torn reads during `git gc` and leaves database state out of sync.

## Tier 1: Backing Up Git Repositories

### Option A: `git bundle` for Portable, Self-Verifying Archives

`git bundle create` serializes all reachable objects and refs into a single binary file that can be verified with `git bundle verify` and restored via `git clone` or `git fetch`. Because it runs through Git's own object-packing engine, it never captures half-written `.pack.tmp` files.

```bash
#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="/var/git/repos/org/core.git"
BACKUP_DIR="/var/backups/git/org"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BUNDLE_FILE="${BACKUP_DIR}/core-${STAMP}.bundle"

mkdir -p "${BACKUP_DIR}"

# --all includes refs/heads/*, refs/tags/*, and internal forge refs (refs/pull/*, etc.)
git -C "${REPO_DIR}" bundle create "${BUNDLE_FILE}" --all

# Verify bundle integrity and header prerequisites immediately
git bundle verify "${BUNDLE_FILE}" >/dev/null
echo "Verified bundle: ${BUNDLE_FILE}"
```

Note that `git bundle` does not capture repository `config`, `hooks/`, or `description`—archive those small metadata files separately alongside the bundle.

### Option B: Snapshot + Content-Defined Deduplication (`restic` / `borg`)

For thousands of repositories totaling multiple terabytes, full daily bundles waste CPU and storage. Instead, take a **CoW filesystem snapshot** (LVM, ZFS, or EBS snapshot) to freeze the repository tree at a single instant, then back up the read-only snapshot using a deduplicating tool like `restic` or `borg`:

```bash
# 1. Freeze a consistent ZFS snapshot of all bare repositories
zfs snapshot tank/git-repos@backup-daily

# 2. Stream deduplicated, encrypted chunks to S3-compatible object storage
restic -r s3:https://s3.example.com/forge-backups backup \
  /tank/git-repos/.zfs/snapshot/backup-daily \
  --tag git-repos \
  --exclude "*.tmp"

# 3. Release the snapshot
zfs destroy tank/git-repos@backup-daily
```

> [!WARNING]
> If your forge uses `objects/info/alternates` to deduplicate forked repositories against a shared object pool, backing up or restoring a fork without its pool repository leaves the fork unreadable (`fatal: bad object`). Always back up object pools alongside forks, or run `git repack -a -d` before archiving standalone repositories.

## Tier 2: Database, Blobs, and Secrets

Coordinate the database and object stores with the repository snapshot window:

1. **PostgreSQL**: Use `pgBackRest` or `WAL-G` for base backups + continuous WAL archiving, or `pg_dump --format=custom` for smaller instances (under ~100 GB).
2. **LFS, Artifacts, and Packages**: Enable S3-compatible **Cross-Region Replication (CRR)** and **versioning** on your object storage buckets.
3. **Secrets and Host Keys**: Encrypt and store application secret files (`gitlab-secrets.json`, Gitea `app.ini`, SSH host keys) in a separate KMS-encrypted vault or offline escrow—never in the same unencrypted directory as the database dump.

```bash
# Combined database + config backup with immediate structural verification
pg_dump --format=custom --compress=zstd --file="/var/backups/db/forge-${STAMP}.dump" vcs_prod
pg_restore --list "/var/backups/db/forge-${STAMP}.dump" >/dev/null
```

## Immutable Backups and Retention (3-2-1-1-0 Rule)

Modern ransomware targets backup infrastructure first—deleting S3 buckets, wiping `restic` repositories, or corrupting snapshots. Enforce immutability at the storage layer:

- **S3 Object Lock (WORM)**: Configure the backup bucket with `COMPLIANCE` or `GOVERNANCE` mode retention (e.g., 30 days) so even compromised root/IAM credentials on the Git server cannot delete or overwrite recent backups.
- **Retention Schedule**: Keep hourly snapshots for 24 hours, daily for 14 days, weekly for 8 weeks, and monthly for 12 months.
- **Automated Restore Drills**: Run a weekly CI or systemd job on an isolated restore host that pulls the latest `restic` snapshot and `pg_dump`, restores them, and runs `git fsck --full` on a random sample of repositories.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Production Mitigation |
| :--- | :--- | :--- |
| **Torn Reads During `rsync` Backup** | `git gc` or `repack` deletes old packfiles while `rsync` is scanning `/objects/pack` | Always back up from a ZFS/LVM/EBS snapshot, `git bundle`, or `git clone --mirror` rather than live mutable directories |
| **Broken Forks After Single-Repo Restore** | Restored fork references `objects/info/alternates` pointing to a missing or un-restored pool repo | Track `alternates` dependencies in backup metadata and restore the parent/pool repository first |
| **Ransomware Wipes Backup Bucket** | Git server holds IAM `s3:DeleteObject` permissions on the backup destination | Grant the backup agent append-only `s3:PutObject` and enforce S3 Object Lock retention policies |
| **Silent Backup Rot** | Backup job exits `0` on an empty directory or corrupted archive without validation | Assert non-zero object counts, run `git bundle verify` / `pg_restore --list`, and alert on backup size anomalies |
