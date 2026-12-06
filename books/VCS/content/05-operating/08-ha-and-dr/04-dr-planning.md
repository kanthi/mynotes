---
title: Disaster Recovery Planning
---

# Disaster Recovery Planning

Disaster recovery (DR) for a version control platform is not a file-copy problem; it is a multi-plane consistency problem. A modern Git hosting stack (GitLab, Forgejo, Gitea, or GitHub Enterprise Server) splits state across three independent storage planes:

1. **Git object and reference storage**: bare repositories on POSIX/NVMe filesystems or distributed Git storage nodes (such as Gitaly).
2. **Relational metadata database**: PostgreSQL storing user accounts, RBAC permissions, pull requests, review approvals, branch protection rules, and CI job records.
3. **Object and artifact storage**: S3-compatible buckets holding Git LFS objects, container registry layers, release binaries, and CI build logs.

Restoring these three planes to different points in time produces a corrupt, split-brain platform. If the relational database is restored to `14:00 UTC` while Git storage is restored to `14:15 UTC`, pull requests reference missing commits, merge-base caches disagree with `refs/pull/*/head`, and branch protection rules can silently fail to match newly pushed refs.

## Recovery Objectives Across Storage Planes

Every DR plan begins by defining explicit Recovery Point Objectives (RPO) and Recovery Time Objectives (RTO) per failure tier. Because Git is distributed, developer workstations already hold full object graphs for active branches, but they do not hold pull request metadata, CI secrets, or server-side reflogs.

| Failure Tier | Scope | Target RPO | Target RTO | Primary Recovery Mechanism |
| :--- | :--- | :--- | :--- | :--- |
| **Tier 1: Logical** | Single repo corruption, accidental `push --force`, deleted branch | 0 – 5 min | < 15 min | Server-side reflog / quarantine restore, `git bundle` snapshot |
| **Tier 2: Zonal** | Storage node failure, single AZ outage | 0 – 60 sec | < 30 min | Synchronous DB failover + replicated Git storage (Praefect / ZFS send) |
| **Tier 3: Regional** | Full datacenter loss, ransomware, control-plane compromise | 5 – 15 min | 2 – 4 hours | Cross-region immutable snapshots + IaC rebuild + DNS cutover |

> [!IMPORTANT]
> Never treat developer clones as an official backup for Tier 1 or Tier 3 recovery. Shallow clones (`--depth=1`), partial clones (`--filter=blob:none`), and sparse checkouts are standard in 2025–2026 CI and workstation workflows; they lack full history and never contain server-side refs such as `refs/pull/*` or `refs/merge-requests/*`.

## Enforcing Cross-Plane Consistency

To prevent skew between PostgreSQL, bare Git repositories, and S3 object storage during backup and restore:

1. **Quiesce or snapshot atomically where supported**: On single-node appliances, use filesystem-level snapshots (LVM, ZFS, or EBS snapshots) coordinated with `pg_backup_start()` / `pg_backup_stop()` or an application maintenance mode.
2. **Anchor restores to the database timestamp**: In distributed deployments where Git storage and PostgreSQL cannot share a single atomic snapshot, restore PostgreSQL to an exact WAL point-in-time, then restore Git repositories from the latest snapshot taken *at or after* that timestamp, or run platform reconciliation jobs (`gitlab-rake gitlab:doctor:secrets` and repository verification workers) immediately after boot.
3. **Protect object storage with versioning and Object Lock**: Enable S3 bucket versioning and Object Lock (Governance or Compliance mode) on LFS and artifact buckets so ransomware or an automated retention bug cannot purge blobs referenced by older repository snapshots.

## Tiered Recovery Runbooks

### Tier 1: Recovering a Force-Pushed or Deleted Ref

When a protected branch is force-pushed or deleted due to a misconfigured rule or compromised token, full-platform restore is unnecessary and destructive to other teams.

```bash
#!/usr/bin/env bash
set -euo pipefail

# Recover a deleted or overwritten ref from a bare repository's reflog or dangling commits
REPO_PATH="/var/opt/vcs/repositories/org/service.git"
TARGET_REF="refs/heads/main"

# 1. Inspect server-side reflog if enabled (core.logAllRefUpdates = always)
git -C "${REPO_PATH}" reflog show "${TARGET_REF}" --date=iso -n 10 || true

# 2. If the ref was deleted, its reflog was removed under the files backend.
# Locate unreachable commits sorted by committer timestamp.
git -C "${REPO_PATH}" fsck --unreachable --no-reflogs 2>/dev/null \
  | awk '/unreachable commit/ {print $3}' \
  | xargs -r git -C "${REPO_PATH}" show -s --format='%ci %H %an %s' \
  | sort -r | head -n 20
```

Once the target commit OID is verified, restore the ref atomically using `git update-ref` with the expected old OID (or `0000...` if deleted) to avoid racing with concurrent pushes:

```bash
# Atomic compare-and-swap ref restoration
OLD_OID="0000000000000000000000000000000000000000"
RECOVERED_OID="a1b2c3d4e5f678901234567890abcdef12345678"

git -C "${REPO_PATH}" update-ref "${TARGET_REF}" "${RECOVERED_OID}" "${OLD_OID}"
```

### Tier 3: Cold-Site Reconstruction and Verification

A regional rebuild requires bootstrapping infrastructure from Infrastructure as Code (IaC), restoring secrets outside the backup archive (KMS keys, database encryption keys, and SSH host keys), and validating repository integrity before opening traffic to CI runners and developers.

```python
#!/usr/bin/env python3
"""Verify restored bare repositories against a pre-backup ref manifest and run git fsck."""

import json
import subprocess
import sys
from pathlib import Path


def check_repo(repo_dir: Path, expected_refs: dict[str, str]) -> list[str]:
    errors: list[str] = []

    fsck = subprocess.run(
        ["git", "-C", str(repo_dir), "fsck", "--full", "--no-dangling"],
        capture_output=True,
        text=True,
    )
    if fsck.returncode != 0:
        errors.append(f"fsck failed: {fsck.stderr.strip()}")

    show_ref = subprocess.run(
        ["git", "-C", str(repo_dir), "show-ref"],
        capture_output=True,
        text=True,
    )
    actual_refs: dict[str, str] = {}
    for line in show_ref.stdout.splitlines():
        if not line.strip():
            continue
        oid, refname = line.split(" ", 1)
        actual_refs[refname] = oid

    for refname, expected_oid in expected_refs.items():
        actual_oid = actual_refs.get(refname)
        if actual_oid != expected_oid:
            errors.append(
                f"ref mismatch {refname}: expected {expected_oid}, got {actual_oid}"
            )

    return errors


def main() -> int:
    manifest_path = Path(sys.argv[1])
    repos_root = Path(sys.argv[2])
    manifest: dict[str, dict[str, str]] = json.loads(manifest_path.read_text())

    failed = 0
    for rel_repo, expected_refs in manifest.items():
        repo_dir = repos_root / rel_repo
        if not repo_dir.exists():
            print(f"[FAIL] {rel_repo}: missing directory")
            failed += 1
            continue
        errs = check_repo(repo_dir, expected_refs)
        if errs:
            print(f"[FAIL] {rel_repo}: {'; '.join(errs)}")
            failed += 1
        else:
            print(f"[OK]   {rel_repo} ({len(expected_refs)} refs verified)")

    return 1 if failed else 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <ref-manifest.json> <repos-root>", file=sys.stderr)
        sys.exit(2)
    sys.exit(main())
```

> [!TIP]
> Preserve SSH host keys (`/etc/ssh/ssh_host_*` or the Git server's dedicated SSH keypair) in your external secrets manager. If a DR failover regenerates SSH host keys, every developer workstation and CI runner will abort connections with `REMOTE HOST IDENTIFICATION HAS CHANGED`.

## Failure Modes in DR Execution

- **Circular KMS dependency**: Encrypting backups with a KMS key or Vault instance that is itself hosted inside the failed region prevents decryption during a Tier 3 outage. Replicate KMS keys multi-region or escrow offline recovery shares.
- **Unverified LFS pointer integrity**: Restoring a repository without its corresponding LFS objects leaves valid Git commits whose working-tree checkouts fail at `git-lfs smudge` time. Include `git lfs fsck` in DR validation drills.
- **Webhook storm on failover**: Restoring a database with thousands of queued or in-flight webhook jobs can trigger a thundering herd against CI systems upon startup. Start background workers in paused mode, drain or expire stale jobs, and then resume.
- **Stale DNS TTLs**: High TTLs (`3600s`) on `git.example.com` delay automated CI recovery even after the standby cluster is healthy. Keep DNS TTLs at `60s` for active-passive VCS endpoints.
