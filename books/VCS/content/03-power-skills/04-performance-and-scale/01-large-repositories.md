---
title: Large Repositories
---

# Large Repositories

A repository can be "large" in four independent ways, and each requires a different architectural response:

1. **Deep commit history**: Hundreds of thousands of commits (for example, the Linux kernel or Chromium).
2. **Wide working tree**: Hundreds of thousands of tracked files in `HEAD` (monorepos).
3. **Heavy binary blobs**: Large media, datasets, firmware images, or build artifacts committed over time.
4. **High ref count**: Tens of thousands of branches and tags in `.git/refs/` (CI/CD automation, per-PR refs).

Diagnosing which dimension is hurting your repository prevents applying the wrong fix.

## Measuring Repository Shape with `git-sizer` and Native Tools

Before tuning or rewriting history, measure object counts, tree fanout, and pack sizes using Git's built-in `count-objects` and `rev-list` commands:

```bash
# Inspect loose vs packed object counts and total pack size
git count-objects -vH

# Count commits, trees, and blobs reachable from HEAD
git rev-list --objects --all | wc -l

# Find the largest blobs in the entire repository history
git rev-list --objects --all \
  | git cat-file --batch-check='%(objecttype) %(objectname) %(objectsize) %(rest)' \
  | awk '$1 == "blob" {print $3, $2, $4}' \
  | sort -nr \
  | head -n 20
```

Look for these thresholds in production repositories:
- **Pack size > 2–5 GiB** or **single blobs > 50 MiB**: History contains binaries that do not delta-compress well; evaluate Git LFS or history cleanup (`git-filter-repo`).
- **Files in `HEAD` > 50,000**: `git status` and `git checkout` become I/O-bound; enable `core.fsmonitor`, `core.untrackedCache`, and sparse-checkout cone mode.
- **Refs > 10,000**: Loose ref directories slow down `git fetch`, `git push`, and tab completion; migrate to the `reftable` backend or prune stale refs aggressively.

## Scaling Refs with `reftable`

Traditional Git stores refs as individual files under `.git/refs/` plus a flat `.git/packed-refs` file. Creating or deleting a single branch with 100,000 refs in `packed-refs` requires rewriting the entire `packed-refs` file on disk.

Git 2.45+ introduced production support for the **`reftable`** ref storage backend, which stores refs and reflogs in compacted binary blocks (similar to an LSM-tree):

```bash
# Initialize a new repository with the reftable backend
git init --ref-format=reftable

# Migrate an existing repository (Git 2.45+)
git refs migrate --ref-format=reftable
```

> [!NOTE]
> Check that all tooling interacting directly with `.git/` (custom hooks, backup scripts, or older Git binaries in containers) uses Git 2.45+ or `git for-each-ref` / `git show-ref` rather than reading `.git/refs/` or `.git/packed-refs` directly.

## Scaling Monorepos with `scalar`

`scalar` ships as a first-class command with Git (since Git 2.38) to configure large-repository optimizations in one step. Instead of manually tuning a dozen `core.*`, `feature.*`, and `maintenance.*` keys, `scalar clone` sets up:

- Partial clone (`--filter=blob:none`) by default
- Sparse checkout in cone mode (`--cone`)
- Background maintenance (`git maintenance start`)
- Built-in filesystem monitor (`core.fsmonitor=true`)
- `commit-graph`, `multi-pack-index`, and `index.threads`

```bash
# Clone only top-level files and fetch blobs on demand
scalar clone https://github.com/org/monorepo.git

# Inside the clone, materialize only the services you work on
cd monorepo/src
git sparse-checkout set services/billing packages/auth-sdk
```

To apply `scalar`'s recommended configuration to an existing non-scalar clone without re-cloning:

```bash
scalar register /path/to/existing-repo
```

## Separating Large Binaries from Source History

Git's delta compression works well on line-oriented source code and poorly on compressed archives, images, ML weights, and compiled binaries. Keeping multi-megabyte binaries in core Git history bloats every clone permanently.

- **Git LFS (Large File Storage)**: Replaces tracked binary files in Git trees with tiny text pointer files and stores the binary payloads in an external LFS object store, fetched lazily on checkout.
- **Artifact registries / object storage**: For build outputs, container images, and datasets, store immutable checksummed references (such as OCI digests or lockfiles) in Git rather than the binaries themselves.

> [!WARNING]
> Adding `.gitattributes` rules for Git LFS only affects *future* commits. Existing large blobs already in history remain in packfiles until rewritten with `git filter-repo` or `git lfs migrate import`.

## Failure Modes in Large Repositories

| Failure Mode | Root Cause | Fix |
| :--- | :--- | :--- |
| `git status` takes > 5 seconds | Full working-tree `lstat()` scan on 100k+ files | Enable `core.fsmonitor=true` and `core.untrackedCache=true` |
| `git push` or `git gc` runs out of RAM | Pack-objects window/memory defaults exceeded on large blobs | Set `pack.windowMemory`, `pack.packSizeLimit`, or move binaries to LFS |
| CI runners time out cloning | Full history + all blobs downloaded on every ephemeral job | Use `--filter=blob:none` or `--depth=1` in CI |
| Branch deletion/creation stalls | Massive `.git/packed-refs` rewrite | Prune dead refs or migrate to `reftable` (`git refs migrate`) |

Related chapters: [Theory: Scale is Reachability and Pack Shape](00-theory.md), [Shallow, Partial, and Sparse Clones](02-shallow-sparse-partial.md), [Performance Tuning](03-performance-tuning.md), and [Git Maintenance](04-git-maintenance.md).
