---
title: Shallow, Partial, and Sparse Clones
---

# Shallow, Partial, and Sparse Clones

Full `git clone` downloads every commit, every tree, and every historical version of every file, then checks out the entire working tree. For CI pipelines, monorepos, and developer laptops, Git provides three orthogonal mechanisms to cut network transfer, disk usage, and working-tree size: **shallow clones**, **partial clones**, and **sparse checkout**.

## Comparing the Three Dimensions

| Mechanism | What It Omits | Network Saved | Local Disk Saved | Best For |
| :--- | :--- | :--- | :--- | :--- |
| **Shallow clone** (`--depth=N`) | Commit history older than $N$ commits | High | High | Ephemeral CI builds and release tarballs |
| **Partial clone** (`--filter=...`) | Historical blobs or trees (fetched lazily on demand) | High | High | Developer clones of large/long-lived repos |
| **Sparse checkout** (`git sparse-checkout`) | Files outside selected directories in the working tree | None alone (pair with `--filter=blob:none`) | Working tree only | Monorepos with many independent services |

## Shallow Clones (`--depth`)

A shallow clone truncates the commit DAG at a specified depth by recording graft points in `.git/shallow`.

```bash
# Clone only the latest commit of the default branch
git clone --depth=1 --single-branch https://github.com/org/repo.git

# Clone only commits from the last 14 days
git clone --shallow-since="14 days ago" https://github.com/org/repo.git
```

### Converting or Deepening a Shallow Clone

If you need deeper history later—for example, to run `git bisect` or compute a merge base—deepen or unshallow the clone:

```bash
# Fetch 100 more commits of history
git fetch --deepen=100

# Convert to a full clone
git fetch --unshallow
```

> [!WARNING]
> Shallow clones break operations that rely on full ancestry: `git blame` stops at the graft boundary, `git describe` may fail if no tag is within `--depth`, and `git bisect` cannot search past `.git/shallow`. Use shallow clones for disposable CI jobs, not active development.

## Partial Clones (`--filter`)

Partial clones download the full commit and tree graph (or commits only) while omitting blobs until a command actually reads them. Git configures a **promisor remote** (`remote.origin.promisor = true` and `remote.origin.partialclonefilter`) so missing objects are fetched transparently on demand.

```bash
# Blobless clone: downloads all commits and trees, omits historical file contents
git clone --filter=blob:none https://github.com/org/repo.git

# Treeless clone: downloads commits only, fetches trees and blobs on demand
git clone --filter=tree:0 https://github.com/org/repo.git

# Size-filtered clone: omits blobs larger than 5 MiB
git clone --filter=blob:limit=5m https://github.com/org/repo.git
```

### Choosing Between `blob:none` and `tree:0`

- **`--filter=blob:none` (Recommended for developers)**: `git log`, `git branch`, `git merge-base`, and `git status` all work offline with zero network calls because all commits and trees are local. Only `git checkout`, `git show <old-commit>:<file>`, or `git blame` triggers a lazy batch fetch for missing blobs.
- **`--filter=tree:0` (Recommended for short-lived CI bots)**: Produces the smallest initial clone, but commands that inspect trees (`git log --stat`, `git diff`, `git grep`) trigger repeated network round trips to fetch missing trees.

> [!CAUTION]
> Never run `git log -S` or `git grep` across all history on a blobless clone over a slow link—each commit's missing blobs will be fetched from the promisor remote in batches. Scope searches to recent commits or specific paths.

## Sparse Checkout (`git sparse-checkout`)

Sparse checkout restricts which directories exist in your working tree without altering commit history. Modern Git uses **cone mode** (`--cone`, default since Git 2.37), which matches whole directories using hash-set lookups rather than slow `.gitignore`-style regex patterns.

### Combining Partial Clone + Sparse Checkout

Pairing `--filter=blob:none --sparse` avoids downloading blobs for directories you never check out:

```bash
# 1. Clone with no blobs and only root-level files checked out
git clone --filter=blob:none --sparse https://github.com/org/monorepo.git
cd monorepo

# 2. Check out only the directories you need (cone mode)
git sparse-checkout set services/orders libs/common

# 3. Add another directory later
git sparse-checkout add services/payments

# 4. Inspect active sparse patterns
git sparse-checkout list

# 5. Disable sparse checkout and materialize the full tree
git sparse-checkout disable
```

In cone mode, Git automatically includes files at the root of the repository (such as `README.md`, `Makefile`, `go.mod`, or `.gitignore`) plus every file under the directories listed in `git sparse-checkout set`.

### Sparse Index Optimization

With `index.sparse=true` (enabled automatically by `scalar` and `git sparse-checkout init --cone --sparse-index`), Git keeps unmaterialized directories as single collapsed tree entries in `.git/index` instead of expanding millions of file entries. Commands like `git status`, `git add`, and `git commit` run in milliseconds regardless of total monorepo size.

```bash
# Enable sparse index on an existing cone-mode sparse checkout
git sparse-checkout init --cone --sparse-index
```

## CI/CD Decision Matrix

| CI Job Type | Recommended Clone Strategy | Reason |
| :--- | :--- | :--- |
| Build & unit test on PR tip | `git clone --depth=1 --single-branch` | Minimal bandwidth; no history needed |
| Lint / diff-only check on PR | `git clone --filter=blob:none --depth=2` | Fast diff between `HEAD^` and `HEAD` |
| Monorepo path-scoped build | `git clone --filter=blob:none --sparse` + `sparse-checkout set` | Downloads only relevant service blobs |
| Release / `git describe` / changelog | `git clone --filter=blob:none` (full depth) | Needs full commit DAG and tags |

Related chapters: [Theory: Scale is Reachability and Pack Shape](00-theory.md), [Large Repositories](01-large-repositories.md), [Performance Tuning](03-performance-tuning.md), and [Git Maintenance](04-git-maintenance.md).
