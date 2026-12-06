---
title: Migration Strategies
---

# Migration Strategies

Migrating a source-code repository in production means moving a directed acyclic graph (DAG) of commits, references, binary blobs, and forge metadata (pull requests, branch protections, webhooks, CI/CD triggers) without corrupting history or stalling engineering teams. A successful migration treats the repository as stateful infrastructure: you inventory it, test-run the transfer against a staging target, verify cryptographic checksums, execute a bounded cutover, and keep a deterministic rollback path.

## Migration Patterns

Choosing a migration pattern depends on repository size, active commit velocity, and how tightly CI/CD pipelines are coupled to the source forge.

| Pattern | Downtime | Rollback Complexity | Best Suited For |
| :--- | :--- | :--- | :--- |
| **Big-bang cutover** | Minutes to hours (freeze window) | Low (re-enable writes on source) | Small-to-medium repos (< 5 GB), low-churn services, weekend cutovers |
| **Incremental / Phased** | Near zero per team | Medium (split state across forges) | Large monorepos or multi-team orgs migrating service by service |
| **Shadow / Mirror** | Seconds at DNS/remote flip | Very low (source stays warm) | High-velocity 24/7 repos requiring soak-testing of target CI/CD |

### Big-Bang Cutover

In a big-bang cutover, you place the source repository in read-only mode, perform a final delta sync (`git push --mirror` or `git fast-import`), run automated verification, and switch developer remotes and CI webhooks to the target. Because writes stop during the sync, you avoid split-brain divergence.

### Incremental and Phased Migration

Phased migrations split a large organization or monorepo into bounded waves. Teams migrate independent repositories first to validate runner authentication, secret scanning, and deployment keys on the target forge. When splitting a monorepo incrementally, you extract subdirectories with `git filter-repo` while keeping a read-only mirror or subtree sync until the final wave completes.

### Shadow Mirroring

Shadow mirroring keeps the target forge continuously updated from the source via a scheduled or webhook-driven `git push --mirror`. Engineers continue pushing to the source while platform teams validate target CI runners, branch protection rules, and artifact registries against live commits. At cutover, you freeze the source, wait for the final mirror job to drain, and promote the target to primary.

> [!IMPORTANT]
> Never enable write-back webhooks in both directions simultaneously. Bidirectional mirroring without a single source of truth creates non-fast-forward races when two developers push to the same branch on different forges within the same sync interval.

## Pre-Migration Inventory and Sizing

Before moving bytes, audit the repository for structural bottlenecks that cause push timeouts, packfile bloat, or rejected pushes on the target forge. Most hosted Git providers enforce per-file size limits (commonly 100 MB) and packfile push limits (often 2–5 GB per push).

```bash
#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="${1:-.}"
cd "$REPO_DIR"

echo "=== Object Count and Pack Size ==="
git count-objects -vH

echo "=== Reference Count by Namespace ==="
git for-each-ref --format='%(refname)' | awk -F/ '{print $1"/"$2}' | sort | uniq -c | sort -rn

echo "=== Top 10 Largest Blobs in History ==="
git rev-list --objects --all \
  | git cat-file --batch-check='%(objecttype) %(objectname) %(objectsize) %(rest)' \
  | awk '$1 == "blob" {print $3, $2, $4}' \
  | sort -nr \
  | head -n 10

echo "=== LFS Tracked Files ==="
if command -v git-lfs >/dev/null 2>&1; then
  git lfs ls-files --all | wc -l
else
  echo "git-lfs not installed"
fi
```

Run `git-sizer` alongside this script when available. Look specifically for:

- **Hidden PR/MR refs**: Forges store pull-request heads under `refs/pull/*` (GitHub) or `refs/merge-requests/*` (GitLab). Pushing `--mirror` blindly to a different forge often fails with `remote rejected` because those namespaces are read-only on the destination.
- **Unpacked or oversized blobs**: Any blob exceeding the target's hard file-size limit must either be migrated to Git LFS or purged with `git filter-repo` before the push.
- **Submodules with relative or deprecated URLs**: Submodules pointing to `git://` or old internal hostnames will break CI clones after cutover unless rewritten in `.gitmodules`.

## Executing a Git-to-Git Host Migration

When migrating between Git hosts (for example, Bitbucket or self-hosted GitLab to GitHub or Forgejo), mirror only the standard namespaces (`refs/heads/*`, `refs/tags/*`, and `refs/notes/*` if used), and transfer Git LFS objects explicitly.

```bash
#!/usr/bin/env bash
set -euo pipefail

SRC_URL="git@old-forge.example.com:platform/core-api.git"
DST_URL="git@new-forge.example.com:platform/core-api.git"
WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT

# 1. Bare mirror clone from source
git clone --bare "$SRC_URL" "$WORKDIR/repo.git"
cd "$WORKDIR/repo.git"

# 2. Fetch all LFS objects from source before switching remotes
git lfs fetch --all origin

# 3. Strip forge-internal refs that destinations reject
git for-each-ref --format='%(refname)' 'refs/pull/' 'refs/merge-requests/' 'refs/environments/' \
  | xargs -r -n1 git update-ref -d

# 4. Push branches, tags, and notes to target
git remote add target "$DST_URL"
git push target 'refs/heads/*:refs/heads/*'
git push target 'refs/tags/*:refs/tags/*'
git push target 'refs/notes/*:refs/notes/*' || true

# 5. Push all LFS objects to target
git lfs push --all target
```

> [!TIP]
> For repositories exceeding 5 GB of pack data, pushing `--all` in a single transaction can hit HTTP/SSH proxy timeouts. Push `main` first, then push release tags and feature branches in batches using `git push target <commit-sha>:refs/heads/main` to seed the object store incrementally.

## Cutover Verification and Rollback

Verification must confirm both Git object parity and forge-level policy parity before lifting the freeze.

```bash
#!/usr/bin/env bash
set -euo pipefail

SRC_REFS="$(mktemp)"
DST_REFS="$(mktemp)"
trap 'rm -f "$SRC_REFS" "$DST_REFS"' EXIT

git ls-remote --heads --tags "$1" | sort -k2 > "$SRC_REFS"
git ls-remote --heads --tags "$2" | sort -k2 > "$DST_REFS"

if diff -u "$SRC_REFS" "$DST_REFS"; then
  echo "OK: All heads and tags match identically."
else
  echo "ERROR: Reference mismatch detected between source and target." >&2
  exit 1
fi
```

After verifying `ls-remote` parity:

1. **Validate LFS availability**: Run a fresh `git clone` into a temporary directory with `GIT_LFS_SKIP_SMUDGE=0` and verify that large binaries resolve to real file payloads rather than `version https://git-lfs.github.com/spec/v1` pointer text.
2. **Test branch protections and CI**: Open a test pull request on a throwaway branch to confirm required status checks, CODEOWNERS reviewers, and deployment secrets fire as expected.
3. **Update developer remotes**: Publish a one-line remote update command (`git remote set-url origin <new-url>`) and keep the source repository read-only (not deleted) for at least 30 days as an immutable audit fallback.

## Failure Modes

- **Silent LFS pointer corruption**: If `git lfs fetch --all` is skipped on the migration host, `git push` succeeds while LFS objects remain absent on the target. Developers only discover the failure later when builds fail with `Object does not exist on the server`. Always run `git lfs fetch --all` and `git lfs push --all` as explicit steps, then test-clone with smudge enabled.
- **CI webhook storms on mass push**: Pushing hundreds of branches and tags to a target forge that already has CI enabled triggers a build per ref. Configure CI workflows to ignore mass-import pushes or enable branch protections and CI triggers *after* the initial `git push` completes.
- **Author identity and CODEOWNERS drift**: If the migration normalizes commit emails or changes usernames across forges, `CODEOWNERS` handles and CLA bots may reject subsequent commits. Map old usernames to new handles in `.github/CODEOWNERS` or `.mailmap` during the staging dry run.
- **Non-Git metadata loss**: `git push` transfers commits, trees, blobs, and tags—not pull request comments, review approvals, issue trackers, or wiki permissions. Use the target forge's API importer (or `gh gei` / GitLab Direct Transfer) when audit compliance requires preserving PR review history, and archive exported JSON/Markdown snapshots of legacy issues.
