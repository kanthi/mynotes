---
title: restore vs reset vs revert
---
# Restore, Reset, and Revert

`git restore`, `git reset`, and `git revert` all undo work, but they operate at different layers of Git's storage model and carry completely different consequences for teammates. Choosing the wrong one either overwrites uncommitted work on disk or rewrites shared branch history.

## Decision Matrix

| Scenario | Command | Rewrites History? | Touches Worktree? |
| :--- | :--- | :--- | :--- |
| Discard unstaged changes in a file | `git restore <file>` | No | Yes (overwrites with Index) |
| Unstage a file without losing disk edits | `git restore --staged <file>` | No | No |
| Pull a file's bytes from an older commit | `git restore --source=<sha> -- <file>` | No | Yes (and/or `--staged`) |
| Undo local unpushed commits (keep edits) | `git reset HEAD~N` | Yes (local branch) | No |
| Undo local unpushed commits (discard edits) | `git reset --hard HEAD~N` | Yes (local branch) | Yes (overwrites tracked files) |
| Undo a commit already pushed to `main` | `git revert <sha>` | No (adds new commit) | Yes (applies inverse diff) |

## `git restore`: Surgical Byte Copying

`git restore` copies file contents from a source tree (by default, the Index when restoring the Working Tree, or `HEAD` when restoring the Index) without moving `HEAD` or any branch pointer.

```bash
# Discard unstaged edits in src/server.go (copies from Index -> Worktree)
git restore src/server.go

# Unstage src/server.go while keeping edits on disk (copies from HEAD -> Index)
git restore --staged src/server.go

# Discard both staged and unstaged edits in src/server.go
git restore --staged --worktree src/server.go

# Restore config.yaml to its exact state 3 commits ago
git restore --source=HEAD~3 -- config.yaml
```

Because `git restore` never touches branch pointers, it is always safe for repository history—though restoring the Working Tree (`--worktree`, the default when `--staged` is omitted) permanently overwrites uncommitted bytes on disk.

## `git reset`: Rewinding Local Branch History

`git reset` moves the current branch ref backward (or forward) to a target commit. Because moving a branch pointer changes which commits are reachable from that branch, `git reset` is a **history-rewriting** operation.

Use `git reset` only when:

1. The commits you are removing exist **only** in your local repository (not yet pushed), or
2. You are on a personal feature branch where force-pushing (`git push --force-with-lease`) is explicitly part of your team's PR workflow.

Never run `git reset` to undo a commit on `main`, `develop`, or any shared release branch. If you reset `main` locally, `git push` will be rejected as a non-fast-forward update; forcing it breaks every teammate's local clone and invalidates CI references.

## `git revert`: History-Preserving Undo for Shared Branches

`git revert <sha>` computes the inverse patch of `<sha>` and creates a **new** commit on top of `HEAD` that undoes `<sha>`'s changes. The original commit remains in the DAG, and history moves forward cleanly via a normal fast-forward push.

```bash
# Revert a single bad commit
git revert 9f3c2a1

# Revert a range of commits (oldest to newest, creating one revert commit per original)
git revert 9f3c2a1^..d4e1b08

# Stage the inverse changes of multiple commits without committing yet, then commit once
git revert --no-commit 9f3c2a1 d4e1b08
git commit -m "revert: roll back broken billing batch"
```

### Reverting a Merge Commit

A merge commit has two (or more) parents, so Git cannot know which side represents the "mainline" without an explicit parent index (`-m 1` or `-m 2`).

```text
M1 ─── M2 ─── M3 (merge commit)
        \     /
         F1 ─ F2
```

In this graph, parent `1` of `M3` is `M2` (the branch you merged *into*, typically `main`), and parent `2` is `F2` (the feature branch).

```bash
# Keep parent 1 (mainline) and undo everything introduced by parent 2 (feature branch)
git revert -m 1 <merge-sha>
```

> [!WARNING]
> **The "Revert of a Revert" Trap:** If you revert merge commit `M3` on `main`, Git records a commit `R1` that deletes `F1` and `F2`'s changes. Later, when the author fixes the bug on the feature branch (`F3`) and merges it back into `main`, `git merge` sees `F1` and `F2` as already in `main`'s history and **only** merges `F3`, silently dropping `F1` and `F2`. Before re-merging a previously reverted branch, revert the revert commit (`git revert <R1-sha>`) on `main` (or rebase the feature branch onto `main` with `--no-ff` / fresh commits).

## Failure Modes and Pitfalls

- **Reverting without `-m` on a merge commit:** Fails with `error: commit <sha> is a merge but no -m option was given.` Always inspect `git show --stat <sha>` first to confirm parent `1` is the mainline.
- **Using `-m 2` by mistake:** Reverts the mainline commits instead of the feature branch, wiping recent `main` changes while keeping the feature branch.
- **Running `git restore .` impulsively:** Overwrites every unstaged modification across the entire repository with no reflog backup. Run `git diff` or `git stash push` first if there is any chance you need those edits later.
- **Resetting a shared branch and force-pushing:** Rewrites commit SHAs already fetched by teammates and CI systems; use `git revert` instead.

## Runnable Example

This script sets up a repository, merges a feature branch with `--no-ff`, reverts the merge with `-m 1`, and demonstrates how re-merging requires reverting the revert first.

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -q -b main

echo "base" > app.txt
git add app.txt
git commit -q -m "chore: base"

# Feature branch adds a feature file
git switch -q -c feat
echo "feature v1" > feat.txt
git add feat.txt
git commit -q -m "feat: add feat.txt"

# Merge feature into main
git switch -q main
git merge -q --no-ff feat -m "Merge branch 'feat'"

# Revert the merge on main (parent 1 is main)
merge_sha=$(git rev-parse HEAD)
git revert -q -m 1 --no-edit "$merge_sha"
revert_sha=$(git rev-parse HEAD)
echo "After revert, feat.txt exists? $(test -f feat.txt && echo yes || echo no)"

# Author adds a fix on feat and tries to merge again without reverting the revert
git switch -q feat
echo "feature fix" >> feat.txt
git add feat.txt
git commit -q -m "fix: patch feat.txt"

git switch -q main
# Reverting the revert restores F1 before merging F2
git revert -q --no-edit "$revert_sha"
git merge -q --no-ff feat -m "Merge branch 'feat' (fixed)"

echo "=== Final feat.txt content ==="
cat feat.txt
```

## Related Chapters

- [Theory: Reset Moves Names; Restore Copies Bytes; Revert Adds a Commit](00-theory.md)
- [Soft, Mixed, and Hard Reset](01-three-modes-of-reset.md)
- [switch, restore, and checkout](04-switch-restore-checkout.md)
