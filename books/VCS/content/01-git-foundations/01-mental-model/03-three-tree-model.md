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
demo=$(mktemp -d) || exit 1
cd "$demo" || exit 1
git init -b main
echo "line 1" > file.txt
git add file.txt
git -c user.name=Demo -c user.email=demo@example.invalid commit -m "Record the first line"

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

## Predict the next commit

The second line is staged and the third exists only in the working file. Inspect the three complete versions before reading another diff.

```bash
git show HEAD:file.txt
git show :file.txt
cat file.txt
git status --short
```

| Command | Final line | What the result describes |
| --- | --- | --- |
| `git show HEAD:file.txt` | `line 1` | Current commit |
| `git show :file.txt` | `line 2` | Staged content for an ordinary commit |
| `cat file.txt` | `line 3` | Current working file |

The short status is `MM file.txt`. The first M records the difference between HEAD and the index. The second records the difference between the index and disk. An ordinary commit at this point would leave the third line unstaged.

```bash
git ls-files --stage file.txt
git rev-parse :file.txt
git hash-object file.txt
```

The object ID in the first command matches the second. The third computes the ID for the file with the extra line and differs in this lab. This comparison works without assuming a particular object ID or repository hash format. A normal `git add` records a blob for the staged content, so the subsequent edit does not change that staged version.

### State Transitions

| Command | Direction of Change | Risk to Unsaved Work |
| :--- | :--- | :--- |
| `git add <path>` | Working Tree $\rightarrow$ Index | Includes the current file, replacing any partial staging for that path |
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
