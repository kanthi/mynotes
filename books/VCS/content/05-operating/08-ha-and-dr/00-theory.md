---
title: Theory
---

# Theory: Backup is Another Clone Plus Metadata Dump

A common misconception when operating a Git platform is that developer laptops already hold distributed backups of every repository. In practice, developer clones only contain the branches each engineer happened to fetch—they lack pull/merge request refs, CI keep-around refs, repository permissions, issue trackers, LFS objects, and container registries. A real Git forge backup is an orchestrated snapshot across **content-addressed Git objects**, **mutable references**, **relational database state**, **external blob stores**, and **cryptographic secrets**.

## Why `git clone` Alone Is Incomplete

Running `git clone` against a repository leaves behind critical forge state:

- **Hidden Internal Refs**: Forges store historical PR/MR head and merge-base commits under `refs/pull/*`, `refs/merge-requests/*`, and `refs/keep-around/*` so that closed pull request diffs remain viewable even after source branches are deleted. Standard `git clone` only fetches `refs/heads/*` and `refs/tags/*`.
- **Repository Configuration and Hooks**: `config` (default branch, `uploadpack` filters, object format), server-side `hooks/`, and `objects/info/alternates` (used for fork deduplication).
- **Relational Metadata**: Issues, code review comments, approval policies, branch protection rules, user identities, SSH public keys, and CI/CD pipeline history live in PostgreSQL/MySQL, not in Git.
- **External Object Stores**: Git LFS binaries, CI job artifacts, release assets, and container registry layers live in S3/MinIO or local object directories.
- **Encryption Keys**: Secret stores (`gitlab-secrets.json`, Gitea `SECRET_KEY`, KMS data keys) decrypt CI/CD environment variables, webhook signing secrets, and 2FA seeds stored in the database.

> [!CAUTION]
> Restoring a PostgreSQL dump and all Git repositories without the application's encryption key file renders every stored CI/CD secret, OAuth token, and runner registration token permanently unreadable.

## The Cross-Store Consistency Boundary

Because Git repositories and the relational database live on separate storage engines, taking an uncoordinated backup creates a **skew window**:

```text
Time t0: pg_dump starts (captures DB state at t0)
Time t1: Developer merges PR #412 -> writes commit C1 to Git disk, updates DB PR #412 -> merged (C1)
Time t2: Git tar/rsync backup runs (captures commit C1 on disk)
Time t3: pg_dump finishes (DB still thinks PR #412 is open, or misses repo created at t1)
```

In the reverse skew direction—if Git is backed up at `t0` and `pg_dump` runs at `t2`—the restored database references commit `C1` and `refs/merge-requests/412/head`, while the restored Git repository has no record of `C1`. The forge UI crashes with `500 Reference not found` or orphan-commit errors when opening that PR.

Minimizing or eliminating this skew requires either:
1. **Atomic or Near-Simultaneous Checkpoints**: Using PostgreSQL snapshot consistency (`pg_basebackup` / WAL archiving) aligned with storage-level snapshots (LVM/ZFS/EBS) taken within milliseconds of a `CHECKPOINT`, or
2. **Forward-Consistent Recovery**: Restoring Git slightly *ahead* of the database (`Git >= DB`), because orphan Git objects are harmless whereas missing Git objects referenced by the database break application invariants.

## Comparing Repository Backup Primitives

| Mechanism | Captures Hidden Refs? | Captures Config/Hooks? | Crash-Consistent Mid-GC? | Incremental Efficiency |
| :--- | :--- | :--- | :--- | :--- |
| **`git clone --mirror`** | Yes (`+refs/*:refs/*`) | No | Yes (protocol-level reachability check) | High over Git wire protocol |
| **`git bundle create --all`** | Yes (if `--all` is passed) | No | Yes (verifiable via `git bundle verify`) | Low unless using incremental `--since` basis |
| **Filesystem `rsync` / `tar`** | Yes | Yes | **No** (can copy half-written pack or pruned loose objects) | High with `restic`/`borg`/`rsync` |
| **ZFS / LVM / EBS Snapshot** | Yes | Yes | Mostly (atomic block point-in-time; safe with `reftable` or atomic ref renames) | Very high (block-level CoW) |

## Verification as an Invariant

A backup archive that has never been test-restored is an unverified hypothesis. Corruption in a single `.pack` file or a missing `objects/info/alternates` target can stay silent for months until an outage forces a restore. Every backup pipeline must periodically restore into an isolated sandbox and assert:

1. `git fsck --full --strict` passes with zero missing or corrupt objects across all restored repositories.
2. `pg_restore` completes cleanly and foreign-key / application health checks pass.
3. Encrypted secrets (CI variables, webhooks) decrypt using the backed-up key material.
