---
title: 'Git under agentic load: packing, refs, and worktree isolation'
---

# Git under agentic load: packing, refs, and worktree isolation

High-throughput agentic workflows subject a Git repository to a stress pattern that rarely occurs in human teams: dozens of concurrent `git commit`, `git fetch`, `git update-ref`, and `git worktree` operations hitting the same `.git` directory or shared server every minute. Under this load, three internal subsystems determine whether latency stays sub-second or degrades into lock timeouts and I/O stalls: **packfile organization**, **the reference backend**, and **worktree isolation boundaries**.

## Packfile Dynamics Under High Commit Velocity

Every `git commit` or `git hash-object -w` writes loose objects (one zlib-compressed file per blob, tree, and commit) into `.git/objects/xx/yyyy...`. When 50 agents generate thousands of commits and intermediate trees per hour, loose objects accumulate rapidly, exhausting filesystem inodes and slowing directory traversal.

### Why `git gc` Fails Under Concurrent Load

Running a traditional `git gc` or `git repack -a -d` rewrites the entire object database into one monolithic packfile and deletes the old packs. Under concurrent agentic load, this causes two failures:

1. **I/O Saturation**: Rewriting a 10 GB base pack every hour saturates disk write bandwidth and evicts hot page-cache pages, stalling every running agent's `git diff` and test runner.
2. **Race Conditions**: Aggressive pruning (`--prune=now`) can delete unreferenced objects created by an in-flight `git commit` or `git receive-pack` before the operation updates its ref.

### Geometric Repacking and Multi-Pack-Index (MIDX)

Modern Git (2.31+) solves this with **geometric repacking** (`git repack --geometric=2`) paired with a **multi-pack-index** (`multi-pack-index`):

```text
  Packfiles before geometric repack (by object count):
    [P1: 1M]  [P2: 400k]  [P3: 300k]  [P4: 50k]  [P5: 40k]  [P6: 10k]
                 └───────────┬──────────────────────┘
                     P2..P6 violate geometric factor 2
                             │
                             ▼  git repack --geometric=2 -d --write-midx
    [P1: 1M]  [P_merged: 800k]
    └─── multi-pack-index (single O(log N) binary lookup across both packs) ───┘
```

With `--geometric=2`, Git ensures each packfile contains at least twice as many objects as the next smaller packfile. Small recent packs are merged together while the multi-gigabyte historical pack `P1` remains untouched. The `multi-pack-index` file indexes all packs in one sorted table, so object lookups never scan multiple `.idx` files.

Run a non-disruptive geometric repack with bitmaps for fast clone/fetch serving:

```bash
git repack --geometric=2 --write-midx --write-bitmap-index -d
```

> [!TIP]
> On repositories serving frequent `git fetch` and `git clone` requests from agents, `--write-bitmap-index` (reachability bitmaps) accelerates `git upload-pack` object counting from seconds of tree-walking to milliseconds of bitwise `OR` operations.

## Reference Backends: `files` vs `reftable`

In Git's traditional `files` backend, every branch or tag is either a tiny file under `.git/refs/` or a line in `.git/packed-refs`. Under heavy agentic load—where agents create, update, and delete hundreds of branches per minute—the `files` backend exhibits severe bottlenecks:

- **Full-File Rewrites**: Deleting a single packed ref requires acquiring `packed-refs.lock` and rewriting the entire `packed-refs` file.
- **Directory Lock Contention**: Parallel `git update-ref` calls creating refs under `refs/heads/agent/*` contend on directory locks and filesystem metadata.
- **Case-Insensitive Filesystem Bugs**: On macOS (APFS) and Windows (NTFS), `refs/heads/Agent-1` and `refs/heads/agent-1` collide silently when stored as loose files.

### Migrating to the `reftable` Backend (Git 2.45+)

Git 2.45 introduced production support for the **reftable** backend (`--ref-format=reftable`), which stores all refs and reflogs in an append-only sequence of binary, prefix-compressed tables managed by a `tables.list` index—similar to an LSM-tree.

```bash
# Initialize a new repository with the reftable backend
git init --ref-format=reftable /srv/git/agent-repo.git

# Migrate an existing repository in-place (Git 2.45+)
git -C /path/to/existing-repo refs migrate --ref-format=reftable
```

Verify the active reference backend:

```bash
git rev-parse --show-ref-format
```

`reftable` delivers three concrete wins under agentic load:

1. **Atomic Multi-Ref Transactions**: Updating 500 refs in one `git update-ref --stdin` transaction writes a single new `.ref` table segment atomically, without rewriting existing refs.
2. **O(log N) Prefix Queries**: `git for-each-ref refs/agents/run-42/` binary-searches only matching keys instead of reading the entire ref database.
3. **Inline Reflogs**: Reflogs live inside the same compressed binary tables rather than thousands of separate files under `.git/logs/`.

> [!IMPORTANT]
> Tools that read `.git/refs/` or `.git/packed-refs` directly from disk (bypassing `git` plumbing commands) will fail on `reftable` repositories. Always use `git for-each-ref`, `git show-ref`, or `git update-ref` in scripts and hooks. For details on reftable internals, see [The Reftable Reference Backend](../01-internals/06-reftable-ref-backend.md).

## Worktree Isolation Boundaries

`git worktree` shares the `.git/objects` and `.git/refs` databases across multiple checked-out directories, but **not everything is isolated by default**. Misunderstanding what is shared versus per-worktree causes subtle agent cross-contamination.

| State / File | Scope | Failure Mode If Misunderstood |
| :--- | :--- | :--- |
| `HEAD`, `index`, `MERGE_HEAD`, `REBASE_HEAD` | Per-worktree (`.git/worktrees/<name>/`) | Safe for parallel commits, rebases, and bisecting |
| Working directory files | Per-worktree | Safe, provided agents do not write outside their worktree root |
| `.git/objects/` (object store) | Shared across all worktrees | Safe for concurrent reads/writes; unsafe for aggressive `gc --prune=now` |
| `.git/refs/heads/*`, `.git/refs/tags/*` | Shared across all worktrees | Two worktrees **cannot** check out the same branch simultaneously |
| `.git/config` | Shared unless `extensions.worktreeConfig=true` | `sparse-checkout` or `core.fsmonitor` in one worktree overwrites others |
| `.git/hooks/` | Shared across all worktrees | A hook reading `$PWD` works, but a hook writing `.git/hook-state` collides |

### Preventing Branch and Index Collisions

1. **Always check out detached `HEAD` or unique per-agent branches**:
   ```bash
   git worktree add --detach /workspaces/agent-101 origin/main
   ```
   Using `--detach` prevents `fatal: 'main' is already used by worktree` errors when multiple agents start from the same base commit.

2. **Enable worktree-scoped configuration** before setting per-agent `sparse-checkout` or user identity:
   ```bash
   git config extensions.worktreeConfig true
   git -C /workspaces/agent-101 config --worktree user.name "Agent-101"
   git -C /workspaces/agent-101 config --worktree user.email "agent-101@ci.local"
   ```

3. **Use `git worktree lock` for long-running tasks**:
   If an automated sweep runs `git worktree prune`, it can remove metadata for worktrees located on temporarily unmounted or slow network volumes. Lock active agent worktrees and unlock on teardown:
   ```bash
   git worktree lock --reason "Agent 101 active run" /workspaces/agent-101
   # ... agent executes ...
   git worktree unlock /workspaces/agent-101
   git worktree remove --force /workspaces/agent-101
   ```

## Monitoring Contention and Throughput

Track four metrics on any host or server running concurrent Git agents:

```bash
# 1. Loose object and packfile count (watch for packs > 20 or loose > 5000)
git count-objects -vH

# 2. Stale worktrees accumulating from crashed agents
git worktree list --porcelain | grep -c '^prunable' || true

# 3. Total ref count (watch for unbounded ephemeral agent refs)
git for-each-ref | wc -l

# 4. Active lock files held by Git processes
find .git -name '*.lock' -ls
```

When `packs` climbs above ~20 or `loose` objects exceed a few thousand, trigger `git maintenance run --task=loose-objects --task=incremental-repack`. When `for-each-ref` grows unboundedly, prune expired `refs/agents/*` namespaces before `files`-backend operations degrade.
