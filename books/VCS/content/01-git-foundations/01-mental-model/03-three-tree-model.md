---
title: The Three-Tree Model
---

# The Three-Tree Model

Git manages local state across three distinct trees: the **Working Tree** on disk, the **Index (Staging Area)** in `.git/index`, and the **`HEAD` Commit** in the object database. Every status check, diff, stage, unstage, and commit moves or compares snapshots among these three trees.

![Git three-tree model showing working tree, index staging area, and HEAD repository](../../../images/diagram-vcs-three-trees.svg)

## The Three Trees Defined

| Tree | Location | Mutability | Purpose |
| :--- | :--- | :--- | :--- |
| **Working Tree** | Checked-out project directory | Directly editable by any tool | Workspace where code is written, built, and tested |
| **Index (Staging Area)** | `.git/index` binary file | Updated via `git add`, `git rm`, `git restore --staged` | Draft of the exact tree snapshot for the next commit |
| **`HEAD` Tree** | `.git/objects/` via `HEAD` ref | Immutable commit snapshot (pointer moves on commit/checkout) | Baseline of the currently checked-out commit |

## Data Flow Across the Trees

Understanding which two trees each command compares prevents accidental data loss:

```bash
mkdir -p /tmp/three-trees && cd /tmp/three-trees
git init -b main
echo "line 1" > file.txt
git add file.txt
git commit -m "initial"

# Modify Working Tree
echo "line 2" >> file.txt
git add file.txt

# Modify Working Tree again without staging
echo "line 3" >> file.txt

# 1. Working Tree vs. Index (unstaged changes)
git diff

# 2. Index vs. HEAD (staged changes ready to commit)
git diff --staged

# 3. Working Tree vs. HEAD (all uncommitted changes)
git diff HEAD
```

Inspecting the Index directly reveals that it stores **blob object IDs**, file modes, and filesystem stat metadata—not diffs:

```bash
git ls-files --stage
```

```text
100644 e69de29bb2d1d6434b8b29ae775ad8c2e48c5391 0       file.txt
```

When you run `git add file.txt`, Git hashes the file into `.git/objects/` as a blob immediately and records that blob's hash in `.git/index`. When you run `git commit`, Git builds tree objects from `.git/index` and writes a commit object—which is why `git commit` is instantaneous even in large repositories.

### State Transitions

| Command | Direction of Change | Risk to Unsaved Work |
| :--- | :--- | :--- |
| `git add <path>` | Working Tree $\rightarrow$ Index | Safe (creates blob in object store) |
| `git commit` | Index $\rightarrow$ `HEAD` (new commit) | Safe |
| `git restore --staged <path>` | `HEAD` $\rightarrow$ Index | Safe (leaves Working Tree intact) |
| `git restore <path>` | Index $\rightarrow$ Working Tree | **Destructive** (overwrites unstaged edits) |
| `git reset --hard` | `HEAD` $\rightarrow$ Index & Working Tree | **Destructive** (discards staged and unstaged edits) |

## Index Scaling Features in Modern Git

In large repositories, scanning tens of thousands of working-tree files on every `git status` is expensive. Modern Git accelerates the Index with three features:

- **Stat cache:** `.git/index` caches `mtime`, `ctime`, `inode`, and file size so `git status` skips hashing unchanged files.
- **Untracked cache & FSMonitor:** `git config core.untrackedCache true` and `git config core.fsmonitor true` (built into Git 2.37+) let an OS file-watcher daemon report only modified paths instead of walking the entire directory tree.
- **Sparse index:** Combined with `git sparse-checkout`, `.git/index` stores collapsed tree entries for directories outside your cone rather than expanding every file path.

## Failure Modes

> [!CAUTION]
> **Failure mode — Destructive `git restore` vs. `git restore --staged`:** Running `git restore <file>` without `--staged` copies the Index version over the Working Tree, permanently erasing unstaged edits that were never hashed into `.git/objects/`. Always verify `git diff` before discarding working-tree changes.

> [!WARNING]
> **Failure mode — Split-state commits (`git commit -a` vs. `git add -p`):** When you stage partial hunks with `git add -p`, the same file has different contents in all three trees (`Working Tree != Index != HEAD`). Running `git commit -a` bypasses your carefully staged Index and commits the entire Working Tree for all tracked files. Use plain `git commit` to commit only what is in the Index.

> [!NOTE]
> **Racy-git timestamps:** If a script modifies a file within the same filesystem timestamp granularity as the previous `git add`, the cached `mtime` matches even though the content changed. Git detects this "racily clean" entry by comparing `index` mtime against the file's mtime and re-hashes the file to remain correct.

For the internal structure of the objects referenced by `HEAD` and the Index, see [Object Types](04-object-types.md).
