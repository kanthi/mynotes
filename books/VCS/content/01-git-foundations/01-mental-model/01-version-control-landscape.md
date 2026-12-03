---
title: The Version Control Landscape
---

# The Version Control Landscape

Version control architectures differ along two primary axes: **where history lives** (centralized server vs. distributed replicas) and **how concurrency is coordinated** (pessimistic file locking vs. optimistic merge). Understanding these trade-offs clarifies why Git behaves the way it does and where modern 2025–2026 tooling extends it.

## Generations of Version Control

| Generation | Representative Systems | Storage Unit | Concurrency Model | Primary Bottleneck |
| :--- | :--- | :--- | :--- | :--- |
| Local (1970s–1980s) | SCCS, RCS | Per-file reverse/forward deltas | Exclusive file locks | Single-machine, no atomic multi-file commits |
| Centralized (1990s–2000s) | CVS, Subversion (SVN), Perforce | Server-side revision tree / changelists | Copy-modify-merge (SVN) or lock-modify-unlock (Perforce) | Network round-trip required for `log`, `diff`, `branch`, `commit` |
| Distributed DAG (2005–present) | Git, Mercurial | Immutable snapshot/changeset DAG | Local commits + asynchronous push/merge/rebase | Monorepo clone size and index scaling without partial clone |
| Next-gen & Hybrid (2024–2026) | Jujutsu (`jj`), Git + Scalar/VFS | Git object store / pluggable backends | First-class conflict objects, working-copy-as-commit | Ecosystem migration and CI/forge integration |

### Centralized vs. Distributed Execution

In Subversion or Perforce, the server holds the canonical history. Creating a branch or inspecting a two-year-old diff requires server access. In Perforce, large game and hardware studios still favor centralized locking for unmergeable binary assets (3D meshes, compiled artifacts) because optimistic merging cannot resolve binary byte conflicts.

In a distributed VCS like Git, every clone is a complete repository with its own object store, ref namespace, and full commit graph. Committing, branching, rebasing, and bisecting execute locally at disk speed with zero network latency. Synchronization happens explicitly at defined boundaries (`fetch`, `pull`, `push`).

## Why Git Replaced Patch-Based DVCS

Early distributed systems modeled history as ordered patch queues (Darcs) or per-file revision logs. Patch-algebra systems struggle with **merge commutativity** and **scale**: replaying thousands of patches to verify a merge state degrades as history grows.

Git's snapshot-DAG design makes three-way merging deterministic:

1. Find the **merge base** (lowest common ancestor in the commit graph).
2. Compare `base` against `ours` and `base` against `theirs`—skipping any directory subtree whose hash is identical across versions.
3. Produce a single new tree and record both parents on the merge commit.

## Modern 2025–2026 Production Landscape

Raw full clones do not scale cleanly to multi-million-file monorepos. Modern Git deployments address this without abandoning the distributed DAG:

- **Partial clones (`--filter=blob:none` / `--filter=tree:0`):** Download commits and trees immediately, fetching file blobs on demand only when checked out or diffed.
- **Sparse checkout (`git sparse-checkout` with cone mode):** Materialize only the directories a team works in, keeping `.git/index` small via sparse-index integration.
- **Scalar & Background Maintenance:** Built into Git (`scalar register`, `git maintenance start`), automating `commit-graph` updates, incremental repacking, and `fsmonitor` daemons.
- **Jujutsu (`jj`):** Increasingly adopted in 2025–2026 on top of standard Git repositories (`jj git init --colocate`). It eliminates the staging area in favor of an automatically snapshotted working-copy commit, treats conflicts as first-class committable values, and maintains an operation log for universal undo—while pushing standard Git commits to GitHub/GitLab.

### Runnable Example: Blobless Partial Clone with Cone Sparse Checkout

```bash
# Clone commit and tree history without downloading historical file blobs
git clone --filter=blob:none --sparse https://github.com/octocat/Hello-World.git /tmp/hello-sparse
cd /tmp/hello-sparse

# Inspect active filter and sparse config
git config --local --get-regexp 'remote\.origin\.partialclonefilter|core\.sparsecheckout'
```

```text
remote.origin.partialclonefilter blob:none
core.sparsecheckout true
```

## Failure Modes Across Architectures

> [!WARNING]
> **Failure mode — Treating a centralized lock workflow like Git:** Teams migrating from Perforce often commit large binary assets directly into Git history expecting server-side cleanup later. Because every clone fetches reachable blobs, removing a large file from `HEAD` does not shrink clones; rewriting history with `git-filter-repo` is required.

> [!IMPORTANT]
> **Failure mode — Offline partial clones:** A `--filter=blob:none` clone trades disk usage for network dependency during historical operations. Running `git log -p` or `git blame` across uncached commits triggers on-demand blob fetches from `origin`; if you are offline, those commands fail with `unable to read <oid>`.

For the graph structure underlying Git's snapshot model, see [The Directed Acyclic Graph](02-directed-acyclic-graph.md).
