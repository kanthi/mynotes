---
title: Storage Architectures
---

# Storage Architectures

A Git hosting platform manages three distinct storage planes with incompatible access patterns:

1. **Git object and reference storage**: Immutable content-addressed blobs, trees, commits, and packfiles alongside mutable refs (`refs/heads/*`, `refs/tags/*`). Workloads are dominated by small random metadata reads, sequential streaming pack generation, and atomic ref-swap operations.
2. **Relational metadata**: Users, permissions, pull/merge requests, review comments, issues, webhooks, and audit logs. Workloads require ACID transactions, complex joins, and secondary indexes.
3. **Large binary and derived artifacts**: Git LFS objects, CI job logs, build artifacts, container layers, and release tarballs. Workloads are append-heavy, high-throughput, and suited to object storage (S3-compatible APIs).

Treating all three planes identically—especially forcing Git repositories onto general-purpose network filesystems—is the primary source of performance collapse and data corruption in self-hosted Git platforms.

## Local POSIX Storage vs. Network Filesystems

Git's on-disk format assumes fast, local POSIX semantics: `stat()`, `open()`, `readdir()`, `fsync()`, and atomic `rename()` within the same directory. On a local NVMe SSD formatted with ext4 or XFS, `stat()` takes microseconds. Over NFSv4 or cloud network filesystems (such as AWS EFS), every metadata syscall incurs a network round-trip.

### Why NFS Breaks Under Git Workloads

- **Metadata amplification**: Checking repository state or negotiating refs (`git-upload-pack`) touches thousands of loose objects or ref files. Multiplying 5,000 `stat()` calls by a 0.5 ms NFS round-trip adds 2.5 seconds of pure syscall wait before transferring a single byte.
- **Locking and repack races**: `git repack` and `git gc` write new `.pack`/`.idx` files and unlink obsolete loose objects and old packfiles. On NFS, unlinking a file that another reader still holds open creates `.nfs*` silly-rename files or triggers `ESTALE` (stale file handle) errors for concurrent `git-upload-pack` processes.
- **Cache coherency lag**: Attribute and directory-entry caching on NFS clients causes one web or SSH worker to miss a ref update or newly written packfile created by another worker, leading to spurious `fatal: bad object` errors.

> [!WARNING]
> Mounting a shared NFS volume across multiple Git application servers does not scale horizontally. As repository count and CI clone concurrency grow, NFS metadata IOPS saturate long before network bandwidth.

## RPC-Fronted Storage (Gitaly and Git-Server Daemons)

Modern high-scale platforms eliminate shared network filesystems for Git data by placing a dedicated RPC daemon directly on the storage node with local NVMe disks. GitLab's **Gitaly** (gRPC), GitHub's **Spokes/DGit**, and SourceHut's service-local repositories follow this pattern.

```text
+-------------------+       gRPC / SSH        +-------------------------+
| Web / API / SSH   | ----------------------> | Storage Daemon (Gitaly) |
| (Stateless Nodes) |                         | + Local git binaries    |
+-------------------+                         +-------------------------+
                                                          |
                                                    Local NVMe (XFS/ext4)
```

In this architecture:

- Application servers never mount `/var/opt/git` or execute `git` over a network share. They issue semantic RPCs such as `FindCommit`, `CommitDiff`, `PostUploadPack`, or `UserMergeBranch`.
- The storage daemon executes native `git` subprocesses (or `libgit2`/custom pack readers) against local disks, preserving OS page-cache locality for hot packfiles.
- Concurrency limits, pack-objects caching, and `cgroups` memory caps live on the storage node, isolating noisy neighbors.

### High Availability and Quorum Replication

Moving Git onto local disks introduces a single point of failure per storage node unless replicated. Production platforms implement replication at the RPC or Git-transaction layer rather than block-level DRBD:

- **Transaction-aware replication**: Systems like Gitaly Cluster (Praefect) or GitHub Spokes intercept `pre-receive` / reference-transaction hooks. A push succeeds only when a quorum of replicas votes `ready` to commit the exact same ref transition and object set.
- **Read-your-writes consistency**: Because replication can lag for async repairs, the router tracks the authoritative primary or generation counter for each repository so a user who just pushed does not hit a stale replica on the next page load.

## Reference Storage: Loose Refs, `packed-refs`, and Reftable

Ref updates are the concurrency bottleneck for monorepos and CI-heavy repositories.

| Format | On-Disk Layout | Lookup Complexity | Atomic Multi-Ref Update | Failure Mode at Scale |
| :--- | :--- | :--- | :--- | :--- |
| Loose refs | One file per ref under `refs/` | $O(1)$ per file, $O(N)$ directory scan | Only via `packed-refs` lock | Inode exhaustion; `readdir()` stalls at $>100\text{k}$ refs |
| `packed-refs` | Single sorted text file | $O(\log N)$ binary search | Rewrites entire file under `packed-refs.lock` | Lock contention and $O(N)$ write amplification on every delete/pack |
| `reftable` | Block-based binary tables with prefix compression | $O(\log N)$ | Append-only new table + atomic stack update | Requires Git $\ge 2.45$ and compatible server tooling |

With traditional `packed-refs`, deleting a single branch in a repository with 200,000 refs forces Git to lock `packed-refs.lock` and rewrite a 15 MB file. Under parallel CI pipelines creating and deleting ephemeral tags, `packed-refs.lock` contention causes push timeouts.

The **`reftable`** backend (standardized in upstream Git 2.45+, and adopted across Gerrit/JGit and Gitaly) stores refs as a stack of immutable, prefix-compressed binary tables. Updating refs appends a tiny delta table and updates `tables.list` atomically, eliminating full-file rewrites and empty-directory race conditions.

## Packfiles, Multi-Pack Indexes, and Fork Deduplication

Git stores objects loosely during initial writes and consolidates them into delta-compressed `.pack` files with `.idx` indexes. At platform scale, two additional structures are critical:

- **Reachability bitmaps (`.bitmap`)**: Precomputed bitsets mapping commits to reachable objects. Without bitmaps, `git-upload-pack` walks the commit and tree graph on every clone; with bitmaps, serving a full clone becomes a fast bitwise `OR` over cached pack slices.
- **Multi-Pack Index (`multi-pack-index` / MIDX)**: Allows Git to index objects across multiple packfiles without rewriting a massive base packfile on every incremental repack.

### Object Pools and Fork Networks

When 5,000 developers fork a 4 GB monorepo, storing 5,000 independent copies wastes 20 TB of disk and destroys page-cache efficiency. Platforms deduplicate forks using **object pools** linked via `objects/info/alternates`:

```text
pool-repo.git/objects/         <-- Shared base packfiles (append-only)
  ^
  |-- fork-1.git/objects/info/alternates
  |-- fork-2.git/objects/info/alternates
```

> [!CAUTION]
> Never run `git gc --prune=now` on a repository or object pool that serves downstream forks via `objects/info/alternates`. If the pool prunes an unreferenced commit or blob that a fork still points to, the fork suffers immediate, unrecoverable repository corruption (`fatal: bad object`). Object pools must remain append-only or prune only after scanning every dependent fork's refs.

## Inspecting Storage Layouts in Practice

You can inspect packfile, bitmap, and `reftable` behavior locally with Git 2.45+:

```bash
# Initialize a bare repository using the modern reftable backend
git init --bare --ref-format=reftable /tmp/demo-reftable.git

# Populate a working clone and push 50 commits
git clone /tmp/demo-reftable.git /tmp/demo-work
cd /tmp/demo-work
for i in $(seq 1 50); do
  echo "entry $i" > data.txt
  git add data.txt
  git commit -q -m "commit $i"
done
git push -q origin main

# Generate a multi-pack index and reachability bitmap on the bare repo
git -C /tmp/demo-reftable.git repack -A -d --write-bitmap-index --write-midx

# Inspect the resulting on-disk structures
ls -la /tmp/demo-reftable.git/reftable/
ls -la /tmp/demo-reftable.git/objects/pack/
git -C /tmp/demo-reftable.git verify-pack -v /tmp/demo-reftable.git/objects/pack/*.idx | tail -n 5
```

Look for `.bitmap` and `multi-pack-index` inside `objects/pack/`, and `tables.list` plus `.ref` table files inside `reftable/`. Notice that `refs/heads/` no longer contains loose files.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| Clone timeouts during traffic spikes | Missing reachability bitmaps; `git-upload-pack` walks entire DAG per clone | Enable geometric repacking with `--write-bitmap-index` and pack-objects caching |
| Push failures (`cannot lock ref`) | `packed-refs.lock` contention or stale `.lock` files after OOM kill | Migrate high-churn repos to `reftable`; clean stale locks older than lease TTL |
| Corrupt fork after upstream force-push | Base repo pruned objects still referenced by a fork via `alternates` | Use dedicated append-only object pools; never link forks directly to a mutable user repo |
| Disk exhaustion during large pushes | `receive-pack` quarantine directories (`incoming-*`) left behind after crashed pushes | Monitor quarantine age and prune orphaned `tmp_objdir-incoming-*` directories |
