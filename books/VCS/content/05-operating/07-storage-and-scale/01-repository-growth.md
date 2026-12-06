---
title: Repository Growth
---

# Repository Growth

"A large repository" is not one problem. Four independent growth vectors degrade Git performance in completely different ways, and applying the wrong fix—such as adding CPU when the bottleneck is ref-advertisement size—wastes capacity without fixing user-facing latency.

## The Four Growth Vectors

| Growth Axis | Primary Symptom | Underlying Mechanism | Primary Mitigation |
| :--- | :--- | :--- | :--- |
| **1. Large Blobs** | Multi-GB clones, OOM during `git repack` | Zlib/delta compression buffers (`pack.windowMemory`) and network transfer of un-delta-able binaries | Git LFS, `filter-repo` cleanup, `core.bigFileThreshold`, partial clone (`--filter=blob:none`) |
| **2. Deep History / Wide Trees** | Slow `git log`, `git status`, `git merge-base` | Traversing millions of commits and hundreds of thousands of tree entries | `commit-graph` with `--changed-paths`, `sparse-checkout` (cone mode), `core.fsmonitor` |
| **3. Reference Explosion** | Slow `git fetch` / `git ls-remote`, lock timeouts | Rewriting `packed-refs` on every ref update; huge `want`/`have` negotiation | `reftable` ref backend, `transfer.hideRefs`, automated pruning of stale CI/PR refs |
| **4. Fork Networks** | Linearly multiplying disk usage across identical repos | Duplicating shared base objects in every fork's `objects/pack/` | Shared object pools (`objects/info/alternates`) with safe GC policies |

## Profiling a Repository Before Tuning

Before changing server configuration, measure which axis dominates. Run the following diagnostic commands inside a bare repository on the server (or a local mirror):

```bash
#!/usr/bin/env bash
set -euo pipefail

REPO="${1:-.}"

echo "=== Object & Pack Summary ==="
git -C "$REPO" count-objects -vH

echo "=== Ref Count ==="
git -C "$REPO" show-ref | wc -l

echo "=== Top 5 Largest Blobs (by compressed size) ==="
git -C "$REPO" rev-list --objects --all \
  | git -C "$REPO" cat-file --batch-check='%(objecttype) %(objectname) %(objectsize:disk) %(rest)' \
  | awk '$1 == "blob" {print $3, $2, $4}' \
  | sort -nr \
  | head -n 5

echo "=== Auxiliary Index Presence ==="
ls -lh "$REPO"/objects/pack/*.bitmap 2>/dev/null || echo "No .bitmap found"
ls -lh "$REPO"/objects/info/commit-graph* 2>/dev/null || echo "No commit-graph found"
```

Interpreting the output:

- **High `count` of loose objects (> 10,000) or high `packs` count (> 50)**: Background repacking (`git maintenance` / `git gc`) is falling behind push volume.
- **Large `size-pack` dominated by a few blobs**: Move binaries out to Git LFS or purge historical build artifacts with `git filter-repo`.
- **High ref count (> 50,000) with `packed-refs`**: Migrate to `reftable` and hide non-client refs (`refs/pull/`, `refs/keep-around/`).
- **Missing `.bitmap` or `commit-graph`**: Enable `repack.writeBitmaps = true` and `git commit-graph write --reachable --changed-paths`.

## Managing Fork Networks Safely with `alternates`

When 1,000 developers fork a 5 GB repository, storing 1,000 independent copies consumes 5 TB. Git solves this with `objects/info/alternates`, a file inside each fork's `objects/info/` directory pointing to a shared bare **object pool** (`pool.git/objects`).

```text
/srv/git/pools/core-pool.git/objects/   <-- shared base packfile + bitmap
/srv/git/forks/alice/core.git/objects/info/alternates  -> ../../pools/core-pool.git/objects
/srv/git/forks/bob/core.git/objects/info/alternates    -> ../../pools/core-pool.git/objects
```

> [!CAUTION]
> Never run `git gc --prune=now` or `git repack -a -d` directly on a shared object pool if forks can point to commits that no longer exist in the pool's own `refs/`. Pruning an object still referenced by a fork corrupts that fork permanently. Production platforms (such as GitLab Gitaly) keep pool refs immutable or copy dangling referenced commits into `refs/keep-around/` in the pool before repacking.

## Geometric Repacking for High-Churn Monorepos

Full `git repack -a -d` rewrites the entire multi-gigabyte packfile on every run, saturating disk bandwidth. Git's **geometric repacking** (`git repack --geometric=2 -d`) maintains a geometric progression of packfile sizes (for example, 10 MB, 20 MB, 40 MB, 80 MB). Only small recent packs are merged together; the multi-gigabyte base pack is left untouched until smaller packs accumulate to half its size.

Pair geometric repacking with automated background maintenance:

```bash
git config --global maintenance.strategy incremental
git -C /srv/git/monorepo.git maintenance run --task=commit-graph
git -C /srv/git/monorepo.git repack --geometric=2 -d --write-bitmap-index
```

In a busy monorepo receiving hundreds of pushes per hour, geometric repacking cuts disk write amplification by an order of magnitude while keeping pack count bounded.
