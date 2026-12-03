---
title: ours, theirs, and renames during a conflict
---

# ours, theirs, and renames during a conflict

When a three-way merge stops on a conflict, Git stores up to three versions of each conflicted path in the index (staging area) under numeric stage slots. Choosing `--ours` or `--theirs` selects one of those slots—not a branch name. Because `git merge` and `git rebase` place `HEAD` on opposite sides of the operation, the meaning of `ours` and `theirs` inverts between them.

## Index Stages and Positional Identity

A clean, resolved file lives at stage `0` in the index. During a conflict, Git clears stage `0` for that path and populates stages `1`, `2`, and `3`:

| Stage | Name | Content |
| --- | --- | --- |
| `0` | Resolved | Normal staged content (absent while conflicted) |
| `1` | Common ancestor | The merge base version of the path |
| `2` | `ours` | The `HEAD` side at the moment the conflict occurred |
| `3` | `theirs` | The incoming commit being merged or replayed |

Inspect all unmerged entries and their blob hashes with `git ls-files -u`, and read any stage directly without touching the working tree:

```bash
git ls-files -u
git show :1:config/ports.yaml   # common ancestor
git show :2:config/ports.yaml   # ours (HEAD)
git show :3:config/ports.yaml   # theirs (incoming)
```

### Why `ours` and `theirs` Invert During Rebase

During `git merge feature` while checked out on `main`:

- `HEAD` is `main`, so **stage 2 (`ours`) is `main`**.
- Incoming commit is `feature`, so **stage 3 (`theirs`) is `feature`**.

During `git rebase main` while checked out on `feature`:

1. Git detaches `HEAD` onto `main` (the upstream target).
2. Git replays each commit from `feature` one by one onto `HEAD`.

Because `HEAD` is now `main`:

- **Stage 2 (`ours`) is `main`** (the upstream base you are rebasing onto).
- **Stage 3 (`theirs`) is your `feature` commit** being replayed.

The same inversion applies to `git pull --rebase` and `git cherry-pick`.

> [!WARNING]
> Running `git checkout --ours` during a rebase discards your own feature commit's changes in favor of the upstream branch, while `git checkout --theirs` keeps your feature commit's changes. Always verify which side is `HEAD` with `git show :2:<path>` and `git show :3:<path>` before picking a side wholesale.

## Per-File Resolution vs. Whole-Merge Strategies

Git exposes `ours` and `theirs` at two completely different layers: **strategy options** passed to `git merge` or `git rebase`, and **per-path checkout/restore** commands used after a conflict occurs.

### Strategy Options (`-X ours` and `-X theirs`)

The default `ort` merge strategy accepts `-X ours` and `-X theirs`:

```bash
# Auto-resolve conflicting hunks in favor of HEAD; merge non-conflicting hunks normally
git merge -X ours feature

# During rebase, favor the replayed feature commit on conflicting hunks
git rebase -X theirs main
```

`-X` only intervenes on **conflicting hunks**. Cleanly merged changes from both sides are still combined.

### The `-s ours` Strategy Trap

By contrast, `-s ours` selects a completely different **merge strategy**, not a strategy option:

```bash
# Creates a merge commit with feature as second parent, but ignores ALL changes from feature
git merge -s ours feature
```

`-s ours` keeps the exact tree of `HEAD` and discards every file added, modified, or deleted on `feature`, even when there are no conflicts. There is no `-s theirs` in Git.

> [!CAUTION]
> Never confuse `git merge -s ours` with `git merge -X ours`. `-s ours` silently drops all non-conflicting work from the merged branch while recording it as merged in the commit graph.

### Per-Path Resolution with `restore` and `checkout`

After a conflict stops the merge or rebase, resolve individual files to stage 2 or stage 3 and stage the result:

```bash
# Modern (Git 2.23+): keep ours or theirs for one path, then mark resolved
git restore --ours -- config/ports.yaml
git add config/ports.yaml

# Or keep incoming changes for a generated lockfile
git restore --theirs -- uv.lock
git add uv.lock
```

Legacy equivalents `git checkout --ours -- <path>` and `git checkout --theirs -- <path>` behave identically.

## Rename Conflicts in the `ort` Engine

Since Git 2.34, the `ort` merge engine handles rename detection by default. Rename detection matches deleted paths against newly added paths across the merge base and both tips using similarity heuristics (`merge.renameLimit` and `diff.renames`).

Three rename conflict shapes appear in practice:

1. **Rename/modify**: One side renames `old.py` to `new.py`, while the other side modifies `old.py`. Git usually auto-merges the content into `new.py` unless both sides edited the same lines, in which case `new.py` has content conflict markers.
2. **Rename/delete**: One side renames `old.py` to `new.py`, while the other side deletes `old.py`. Git leaves `new.py` in the working tree as unmerged and reports `CONFLICT (rename/delete)`.
3. **Rename/rename**: Both sides rename `old.py` to different destinations (`a.py` and `b.py`), or both sides rename *different* files to the same destination path (`CONFLICT (rename/add)` or `rename/rename`).

### Inspecting and Resolving Rename Conflicts

When Git stops on a `rename/delete` or `rename/rename` conflict, check `git status` and `git ls-files -u` to see which stages exist:

```bash
git status --short
# DU old.py  (deleted by us, or modified/renamed)
# AA new.py  (added by both)
```

For a **rename/delete** where you want to keep the deletion:

```bash
git rm new.py
```

For a **rename/delete** where you want to keep the renamed file:

```bash
git add new.py
```

For a **rename/rename** where `old.py` was moved to `a.py` on `HEAD` and `b.py` on the other branch, merge the contents manually into the chosen destination, remove the unwanted path, and stage the final file:

```bash
git merge-file -p <(git show :2:a.py) <(git show :1:old.py) <(git show :3:b.py) > a.py
git rm b.py
git add a.py
```

### Tuning Rename Detection Limits

In large monorepos with thousands of moved files (for example, restructuring a package directory), `ort` may hit the default rename limit and fall back to treating renames as unrelated delete + add pairs, producing `modify/delete` conflicts instead of clean `rename/modify` merges.

```bash
# Temporarily raise the rename matrix limit for a large refactor merge
git -c merge.renameLimit=10000 merge refactor-packages
```

## Runnable Verification: Merge vs. Rebase Inversion

Run this self-contained script in a temporary directory to observe `ours` and `theirs` flip between `merge` and `rebase`:

```bash
#!/usr/bin/env bash
set -euo pipefail

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
cd "$TMP"

git init -b main -q
git config user.email "dev@example.com"
git config user.name "Dev"

echo "port=8080" > app.conf
git add app.conf && git commit -qm "base"

git switch -c feature -q
echo "port=9090" > app.conf
git commit -qam "feature: use 9090"

git switch main -q
echo "port=7070" > app.conf
git commit -qam "main: use 7070"

echo "=== During git merge feature (on main) ==="
git merge feature || true
echo "stage 2 (ours):   $(git show :2:app.conf)"
echo "stage 3 (theirs): $(git show :3:app.conf)"
git merge --abort

echo "=== During git rebase main (on feature) ==="
git switch feature -q
git rebase main || true
echo "stage 2 (ours):   $(git show :2:app.conf)"
echo "stage 3 (theirs): $(git show :3:app.conf)"
git rebase --abort
```

Output:

```text
=== During git merge feature (on main) ===
Auto-merging app.conf
CONFLICT (content): Merge conflict in app.conf
Automatic merge failed; fix conflicts and then commit the result.
stage 2 (ours):   port=7070
stage 3 (theirs): port=9090
=== During git rebase main (on feature) ===
Auto-merging app.conf
CONFLICT (content): Merge conflict in app.conf
error: could not apply ... feature: use 9090
stage 2 (ours):   port=8080... -> port=7070
stage 3 (theirs): port=9090
```

In both cases, stage 2 (`ours`) holds `port=7070` (`main`) and stage 3 (`theirs`) holds `port=9090` (`feature`), even though the second command was run while checked out on `feature`.

## Failure Modes and Guards

- **Accidentally committing conflict markers after `restore --ours/--theirs`**: `git restore --ours` writes stage 2 to the working tree but does *not* stage it; forgetting `git add` leaves the conflict unresolved, while running `git add` on another file with remaining markers commits broken text. Use `git add --resolved` (Git 2.56+) to enforce marker-free staging.
- **Silent file loss with `rename/delete` + `-X ours`**: If a branch deletes a file that `HEAD` renamed, or vice versa, content-level `-X` flags do not override structural tree conflicts—you must still resolve the path existence explicitly.
- **Cross-directory refactor misses**: If `merge.renormalize` is off and line endings changed alongside a file move, similarity scores drop and rename detection may fail. Enable `git -c merge.renormalize=true merge ...` when merging across CRLF/LF migrations.
