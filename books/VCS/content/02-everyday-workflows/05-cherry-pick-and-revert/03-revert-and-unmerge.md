---
title: Revert and Unmerge
---

# `git revert` and Unmerging Changes

Once a commit is pushed to a shared branch (`main` or `release/*`), rewriting history with `git reset` breaks every collaborator's local clone and invalidates CI/CD audit trails. `git revert` undoes changes safely by appending a new commit that applies the exact inverse patch.

## Reverting Single and Multiple Commits

Revert a single commit and open your editor to customize the commit message:

```bash
git revert a1b2c3d
```

Revert without opening an editor (common during incident rollbacks):

```bash
git revert --no-edit a1b2c3d
```

Revert multiple commits into **one** combined rollback commit using `--no-commit` (`-n`), listing commits from newest to oldest to minimize conflicts:

```bash
git revert -n HEAD~0 HEAD~1 HEAD~2
git commit -m "revert: roll back billing v2 migration"
```

Alternatively, pass a range (`A..B`):

```bash
git revert --no-commit A..B
git commit -m "revert: roll back commits A..B"
```

## Unmerging a Merge Commit (`-m 1`)

A merge commit has two parents:

- **Parent 1 (`-m 1`):** The target branch before the merge (for example, `main`).
- **Parent 2 (`-m 2`):** The tip of the merged feature branch (`feat/payments`).

Because a merge commit has multiple parents, `git revert <merge-sha>` refuses to guess which side you want to keep:

```text
error: commit 8c9d0e1 is a merge but no -m option was given.
```

To undo the merged feature branch and restore `main` to its pre-merge state, pass `-m 1`:

```bash
git revert -m 1 8c9d0e1
```

> [!CAUTION]
> Passing `-m 2` instead of `-m 1` treats the feature branch as the baseline and reverts all changes that were on `main`! Always verify parent order with `git show --no-patch --format="%P" <merge-sha>` or `git log --first-parent` before reverting a merge.

## The Re-Merge Trap After Unmerging

Reverting a merge commit removes the feature's **file changes** from `main`, but it does **not** remove the feature's commits from `main`'s ancestry graph:

```text
main:  M0 -------- M1 (merge feat) --- R1 (revert M1)
         \        /
feat:     F1 --- F2 --- F3 (bugfix)
```

Suppose you fix the bug in `F3` on `feat` and merge `feat` into `main` again (`git merge feat`). Git computes the merge-base between `main` and `feat`: it is **`F2`**, not `M0`, because `F1` and `F2` are already reachable from `main` through `M1`!

As a result, Git merges **only `F3`**, silently dropping `F1` and `F2` from `main`.

### How to Re-Introduce a Reverted Branch Safely

Choose one of two clean fixes before re-merging:

1. **Revert the revert on `main`:**

   ```bash
   git switch main
   git revert --no-edit <R1-sha>
   git merge --no-ff feat
   ```

   Reverting `R1` restores `F1` and `F2` onto `main`, and merging `feat` brings in `F3`.

2. **Rebase `feat` with `--force` (`-f`) to generate fresh commit hashes:**

   ```bash
   git switch feat
   git rebase -f main
   ```

   Rebasing with `-f` (or `git rebase --no-ff`) recreates `F1'`, `F2'`, and `F3'` with new SHA hashes that are *not* ancestors of `main`, allowing a clean future merge.

## Runnable Example: The Re-Merge Trap and Its Fix

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -b main
git config user.name "Dev"
git config user.email "dev@example.com"

echo "base" > app.txt
git add app.txt
git commit -m "M0: initial"

# Feature branch adds two files
git switch -c feat
echo "feature part 1" > part1.txt
git add part1.txt
git commit -m "F1: add part1"

echo "broken=true" > part2.txt
git add part2.txt
git commit -m "F2: add part2 (buggy)"

# Merge feat into main, then unmerge it
git switch main
git merge --no-ff feat -m "M1: merge feat"
merge_sha=$(git rev-parse HEAD)

git revert -m 1 --no-edit "$merge_sha"
revert_sha=$(git rev-parse HEAD)
echo "=== After unmerge, files on main ==="
ls -1

# Fix the bug on feat and re-merge WITHOUT reverting the revert
git switch feat
echo "broken=false" > part2.txt
git commit -am "F3: fix part2"

git switch main
git merge --no-ff feat -m "M2: naive re-merge"
echo "=== Files after naive re-merge (part1.txt is MISSING!) ==="
ls -1

# Undo naive re-merge, then revert the revert properly
git reset --hard HEAD~1
git revert --no-edit "$revert_sha"
git merge --no-ff feat -m "M2: proper re-merge after reverting revert"
echo "=== Files after proper re-merge (part1.txt and fixed part2.txt present) ==="
ls -1
cat part2.txt
```

Running this script demonstrates `part1.txt` disappearing during the naive re-merge and returning intact once `revert_sha` is reverted first.

## Failure Modes and Pitfalls

### Reverting a Commit That Later Commits Depend On

If commit `C1` created `utils.go` and commit `C2` added functions to `utils.go`, `git revert C1` will conflict because `C2` modified the file `C1` wants to delete. Either revert `C2` first (`git revert C2 C1`) or resolve the conflict manually.

### Confusing `git revert` with `git restore`

`git revert` creates a new commit undoing an entire historical commit on the branch. To discard uncommitted local edits or restore a single file from another commit without creating a rollback commit for the whole changeset, use `git restore` instead.

## Related Chapters

- [Theory: Cherry-Pick and Revert are Patches with New Hashes](00-theory.md)
- [Restore vs Reset vs Revert](../02-reset-restore-checkout/02-restore-vs-reset-vs-revert.md)
- [Real Production Emergency Scenarios](04-production-emergencies.md)
