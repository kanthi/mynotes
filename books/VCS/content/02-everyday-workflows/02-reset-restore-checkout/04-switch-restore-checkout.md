---
title: switch, restore, and checkout
---
# switch, restore, and checkout

Git 2.23 introduced `git switch` and `git restore` to split `git checkout`'s overloaded responsibilities into two single-purpose commands. In modern 2025–2026 workflows (Git 2.56+), `git switch` handles branch and `HEAD` navigation, `git restore` handles file and tree byte restoration, and `git checkout` remains only for legacy script compatibility.

## Command Mapping

| Task | Legacy `git checkout` | Modern `switch` / `restore` |
| :--- | :--- | :--- |
| Switch to an existing branch | `git checkout main` | `git switch main` |
| Switch to the previous branch | `git checkout -` | `git switch -` |
| Create and switch to a new branch | `git checkout -b feat/auth` | `git switch -c feat/auth` |
| Create or reset branch to start point | `git checkout -B feat/auth main` | `git switch -C feat/auth main` |
| Detach `HEAD` at a tag or SHA | `git checkout v2.4.0` | `git switch --detach v2.4.0` |
| Create an orphan branch (empty history) | `git checkout --orphan docs` | `git switch --orphan docs` |
| Discard unstaged edits in a file | `git checkout -- app.go` | `git restore app.go` |
| Unstage a file (keep disk edits) | `git reset HEAD -- app.go` | `git restore --staged app.go` |
| Discard both staged and unstaged edits | `git checkout HEAD -- app.go` | `git restore -SW app.go` |
| Pull a file from another commit | `git checkout v1.0 -- app.go` | `git restore -s v1.0 -- app.go` |

## `git switch`: Branch and `HEAD` Navigation

`git switch` exclusively moves `HEAD` (and updates the Index and Working Tree to match the target commit). It refuses to overwrite files unless you explicitly pass `--discard-changes` or `--force`.

### Creating, Tracking, and Detaching

```bash
# Create a new branch starting at origin/main
git switch -c feat/rate-limit origin/main

# DWIM (Do What I Mean): if local 'release' doesn't exist,
# but a single remote has 'origin/release', create and track it automatically
git switch release

# Explicitly detach HEAD at a tag (fails without --detach!)
git switch --detach v2.4.0
```

Requiring `--detach` to enter detached `HEAD` state eliminates one of `git checkout`'s most common mistakes: typing a tag name or commit SHA expecting to create a branch and accidentally committing onto a detached `HEAD`.

### Handling Dirty Working Trees During Switch

- Default behavior: aborts if switching would overwrite a modified file in your Working Tree.
- `--merge` (`-m`): performs a three-way merge between the current branch, your uncommitted changes, and the target branch so you can carry local edits onto another branch.
- `--discard-changes`: overwrites local modifications to tracked files to complete the switch cleanly.

## `git restore`: File and Tree Restoration

`git restore` copies file bytes without touching branch refs or `HEAD`. Two flags control the destination:

- `--worktree` (`-W`): writes to the Working Tree. **This is the default** when neither `-W` nor `-S` is specified.
- `--staged` (`-S`): writes to the Index.
- `--staged --worktree` (`-SW`): writes to both the Index and the Working Tree.

One flag controls the source:

- `--source=<tree-ish>` (`-s`): copies from the specified commit or branch instead of the default source (`Index` when restoring `-W`, `HEAD` when restoring `-S`).

```bash
# Copy from Index -> Worktree (discard unstaged edits)
git restore src/main.rs

# Copy from HEAD -> Index (unstage without touching disk)
git restore --staged src/main.rs

# Copy from HEAD~1 -> Index AND Worktree
git restore --source=HEAD~1 --staged --worktree -- src/main.rs
```

### Re-Checking Out Merge Conflicts

During a merge or rebase conflict, `git restore` provides conflict-specific options that `git checkout` previously hid behind obscure flags:

```bash
# Pick our side or their side for a conflicted file
git restore --ours -- config.yaml
git restore --theirs -- config.yaml

# Re-write conflict markers using zdiff3 (shows common ancestor + minimized diff)
git restore --conflict=zdiff3 -- src/router.go
```

> [!TIP]
> Setting `git config --global merge.conflictStyle zdiff3` makes `zdiff3` your default conflict marker format, and `git restore --conflict=zdiff3 <file>` lets you re-inspect any conflict with common-ancestor context even if you already edited the file.

## Why `git checkout` Still Causes Bugs

`git checkout <name>` guesses whether `<name>` is a branch or a file path:

1. If a branch named `<name>` exists, `git checkout <name>` switches to that branch—even if you meant to discard changes to a file named `<name>`.
2. If you pass `<commit> <file>` without `--`, `git checkout` silently overwrites both the Index and the Working Tree for `<file>`.
3. If `<name>` is a tag or SHA, `git checkout <name>` silently detaches `HEAD` without warning.

`git switch` rejects file paths and requires `--detach` for non-branch commits; `git restore` rejects branch-switching semantics. Using `switch` and `restore` turns silent misinterpretations into immediate, safe errors.

## Runnable Example

This script demonstrates the branch-vs-file ambiguity of `git checkout` and shows how `git switch` and `git restore` prevent it.

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -q -b main

echo "original" > release
git add release
git commit -q -m "add release file"

# Create a branch with the exact same name as the file 'release'
git branch release

# Modify the file 'release' on main
echo "dirty edit" > release

# 'git switch release' unambiguously switches branches (and aborts or carries clean changes)
# 'git restore release' unambiguously restores the file 'release' from the Index!
echo "=== Before restore ==="
cat release

git restore release
echo "=== After git restore release ==="
cat release
echo "Current branch is still: $(git branch --show-current)"
```

## Related Chapters

- [Theory: Reset Moves Names; Restore Copies Bytes; Revert Adds a Commit](00-theory.md)
- [Restore, Reset, and Revert](02-restore-vs-reset-vs-revert.md)
- [Detached HEAD](../../01-git-foundations/01-mental-model/07-detached-head.md)
