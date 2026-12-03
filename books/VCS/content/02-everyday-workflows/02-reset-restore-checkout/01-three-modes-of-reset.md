---
title: Soft, Mixed, and Hard Reset
---
# Soft, Mixed, and Hard Reset

When `git reset` is given a commit (such as `HEAD~1`, a branch name, or a SHA), it moves the current branch pointer to that commit and optionally updates the Index and Working Tree. The mode flag—`--soft`, `--mixed`, or `--hard`—controls exactly how far down the three-tree stack the reset reaches.

## How Each Mode Updates the Three Trees

| Mode | Moves Branch Ref (`HEAD`)? | Updates Index? | Updates Working Tree? | Typical Use Case |
| :--- | :--- | :--- | :--- | :--- |
| `--soft` | Yes | No | No | Squash recent commits or edit a commit without re-staging. |
| `--mixed` (default) | Yes | Yes | No | Uncommit and unstage so you can re-split hunks cleanly. |
| `--hard` | Yes | Yes | Yes (tracked files) | Discard local commits and all uncommitted tracked edits. |
| `--keep` | Yes | Yes | Only unchanged files | Rewind commits while aborting if uncommitted edits conflict. |
| `--merge` | Yes | Yes | Only clean/resolved files | Abort a failed merge while preserving unrelated local edits. |

```text
--soft   :  [ Branch Ref ] ──▶ target      (Index & Worktree untouched)
--mixed  :  [ Branch Ref + Index ] ──▶ target      (Worktree untouched)
--hard   :  [ Branch Ref + Index + Worktree ] ──▶ target
```

## `--soft`: Move Only the Branch Pointer

`git reset --soft <commit>` moves the current branch ref to `<commit>` and stops. Both the Index and the Working Tree retain every change from the previous `HEAD`.

### Squashing Multiple WIP Commits

If you made three local commits (`wip 1`, `wip 2`, `fix typo`) and want to combine them into a single clean commit:

```bash
git reset --soft HEAD~3
git status --short
git commit -m "feat(billing): implement invoice retry backoff"
```

Because the Index already holds the combined state of all three commits, `git commit` immediately records the squashed snapshot without running `git add` again.

## `--mixed`: Move the Branch Pointer and Reset the Index

`--mixed` is the default when no mode flag is given (`git reset HEAD~1` is identical to `git reset --mixed HEAD~1`). It moves the branch pointer to `<commit>` and resets the Index to match `<commit>`, while leaving files in the Working Tree untouched.

### Re-Splitting a Premature Commit

Suppose you committed both a refactor and a bug fix in one commit:

```bash
git reset HEAD~1
git add -p
git commit -m "fix(parser): handle trailing comma"
git add -A
git commit -m "refactor(parser): extract token scanner"
```

After `git reset HEAD~1`, all changes from that commit appear as unstaged modifications in `git diff`, ready to be staged selectively with `git add -p`.

## `--hard`: Move the Branch Pointer and Overwrite Tracked Files

`git reset --hard <commit>` moves the branch pointer, resets the Index, and overwrites every tracked file in the Working Tree to match `<commit>`.

```bash
# Discard the last two local commits and any uncommitted tracked edits
git reset --hard HEAD~2

# Match your local branch exactly to the fetched remote branch
git fetch origin
git reset --hard origin/main
```

> [!CAUTION]
> `git reset --hard` permanently destroys any uncommitted modifications in tracked files that were never staged or committed. Before running `--hard` on a dirty working tree, either commit to a temporary branch or run `git stash push -u` first.

### Untracked Files Are Not Removed

`git reset --hard` only touches files tracked in the current Index or target tree. New files you created without `git add` remain on disk. To remove untracked files as well, inspect first with a dry run before cleaning:

```bash
git clean -fd --dry-run
git clean -fd
```

## `--keep`: Safe Rewind with Dirty Working Tree Protection

`git reset --keep <commit>` behaves like `--hard` for files unchanged in your Working Tree, but **aborts** if any file that differs between `HEAD` and `<commit>` also has uncommitted local edits.

```bash
git reset --keep HEAD~1
```

Use `--keep` instead of `--hard` when you want to drop the last commit while keeping unrelated uncommitted work in your editor safe from accidental overwrite.

## Recovering from an Accidental Reset

Every commit-level `git reset` records the previous `HEAD` in two places:

1. **`ORIG_HEAD`**: updated immediately by `reset` (and `merge`/`rebase`) to hold the commit `HEAD` pointed to before the operation.
2. **Reflog (`HEAD@{1}` / `<branch>@{1}`)**: an append-only local log of every ref update.

If you ran `git reset --hard HEAD~2` by mistake and had no uncommitted work, restore the exact prior state immediately:

```bash
# Inspect recent HEAD movements
git reflog -n 5

# Jump back to the commit before the reset
git reset --hard ORIG_HEAD
# Or equivalently using the reflog:
git reset --hard HEAD@{1}
```

If you *did* have staged (indexed) changes before `reset --hard`, their blob objects still exist in `.git/objects` as dangling blobs until `git gc` runs, and can be located with `git fsck --lost-found`. Unstaged working-tree edits that were never passed to `git add` never entered `.git/objects` and cannot be recovered by Git.

## Runnable Example

This script demonstrates the exact difference in `git status` across `--soft`, `--mixed`, and `--hard` in a fresh repository.

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -q -b main

echo "v1" > app.txt
git add app.txt
git commit -q -m "c1: initial"

echo "v2" > app.txt
git add app.txt
git commit -q -m "c2: update to v2"

echo "=== Starting at c2 ==="
git log --oneline

# 1. Soft reset: c2's change stays staged
git reset -q --soft HEAD~1
echo "=== After --soft HEAD~1 ==="
git status --short

# Re-commit c2 so we can test --mixed
git commit -q -m "c2: update to v2"

# 2. Mixed reset: c2's change becomes unstaged
git reset -q --mixed HEAD~1
echo "=== After --mixed HEAD~1 ==="
git status --short

# Re-stage and re-commit c2 so we can test --hard
git add app.txt
git commit -q -m "c2: update to v2"

# 3. Hard reset: c2's change is wiped from Index and Worktree
git reset -q --hard HEAD~1
echo "=== After --hard HEAD~1 ==="
git status --short
echo "app.txt content: $(cat app.txt)"

# 4. Recover c2 via ORIG_HEAD
git reset -q --hard ORIG_HEAD
echo "=== After recovery via ORIG_HEAD ==="
git log --oneline
echo "app.txt content: $(cat app.txt)"
```

## Related Chapters

- [Theory: Reset Moves Names; Restore Copies Bytes; Revert Adds a Commit](00-theory.md)
- [Resetting Paths](03-reset-paths.md)
- [Hands-On: Reset Lab](05-hands-on-reset.md)
