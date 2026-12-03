---
title: Resetting Paths
---
# Resetting Paths

Passing a pathspec to `git reset` changes the command's behavior completely. Unlike commit-level `git reset`, path-level `git reset [<tree-ish>] [--] <pathspec>...` **never** moves `HEAD` or the current branch pointer, and it does **not** accept `--soft`, `--mixed`, or `--hard`. Instead, it copies the index entries for the matching paths from `<tree-ish>` (defaulting to `HEAD`) into the Index, leaving the Working Tree untouched.

## What Path-Level Reset Actually Does

```text
[ Tree-ish (default: HEAD) ] ──(copy path entries)──▶ [ Index ]      (Worktree untouched)
```

When you run `git add config.yaml` and realize you are not ready to commit that file, running:

```bash
git reset HEAD -- config.yaml
# or simply:
git reset -- config.yaml
```

replaces `config.yaml` in the Index with the version recorded in `HEAD`. Your edits to `config.yaml` on disk remain intact.

> [!NOTE]
> In modern Git (2.23 through 2.56+), `git restore --staged -- config.yaml` performs the exact same Index-only copy with clearer intent and fewer traps. `git reset [<tree-ish>] -- <path>` remains valid and common in existing scripts and muscle memory.

## Modern Equivalent: `git restore --staged`

| Legacy `git reset` Form | Modern `git restore` Equivalent | Effect |
| :--- | :--- | :--- |
| `git reset -- <file>` | `git restore --staged -- <file>` | Unstage `<file>` (copy from `HEAD` to Index). |
| `git reset HEAD~2 -- <file>` | `git restore --source=HEAD~2 --staged -- <file>` | Stage `<file>` as it existed in `HEAD~2` without changing disk. |
| `git reset -p -- <file>` | `git restore --staged -p -- <file>` | Interactively unstage individual hunks from the Index. |

## Edge Cases with Path Reset

### Unstaging a Newly Added File

If `new_file.txt` does not exist in `HEAD`, `git reset -- new_file.txt` removes `new_file.txt` from the Index (turning it back into an untracked file in `git status`) while keeping the file on disk.

### Unborn Branch (Repository with Zero Commits)

Before the very first commit in a repository (`git init`), `HEAD` does not point to any commit object yet.

- `git reset -- <file>` still works in modern Git: it removes `<file>` from the Index (treating the unborn `HEAD` as an empty tree).
- `git reset HEAD -- <file>` **fails** with `fatal: ambiguous argument 'HEAD': unknown revision or path not in the working tree`, because `HEAD` resolves to nothing.
- `git rm --cached -- <file>` always works in an unborn repository to unstage a file.

### Pulling an Older Version into the Index Only

You can pass any commit or branch as `<tree-ish>`:

```bash
git reset v1.4.0 -- api/schema.json
```

This stages `v1.4.0`'s version of `api/schema.json` in the Index while keeping your current `api/schema.json` in the Working Tree. Running `git diff` afterward shows the difference between the staged `v1.4.0` file and your Working Tree file; running `git diff --cached` shows what committing right now would change relative to `HEAD`.

### Interactive Hunk Unstaging (`-p`)

To unstage specific hunks of a file while leaving other hunks staged:

```bash
git reset -p -- src/handler.go
# Modern equivalent:
git restore --staged -p -- src/handler.go
```

Git prompts hunk-by-hunk (`Unstage this hunk [y,n,q,a,d,e,?]?`). Answering `y` removes that hunk from the Index without modifying your Working Tree.

## Failure Modes and Pitfalls

- **Passing `--hard` with a path:** Fails immediately with `fatal: Cannot do hard reset with paths.` Git refuses to mix branch-level `--hard` semantics with pathspecs. If you want to overwrite a single file on disk with `HEAD`'s version, use `git restore --staged --worktree -- <file>`.
- **Omitting `--` when a path matches a branch or tag:** If you have both a branch named `main` and a file named `main`, `git reset main` interprets `main` as a commit/branch and resets `HEAD` to `main`! Always separate pathspecs with `--`: `git reset -- main`.
- **Expecting `git reset HEAD <file>` to discard disk changes:** Path-level `git reset` only updates the Index. Your Working Tree file still contains the edits until you run `git restore -- <file>`.

## Runnable Example

This script demonstrates unstaging a modified file, unstaging a newly added file, and staging an older version of a file via path-level reset.

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -q -b main

echo "v1" > app.txt
git add app.txt
git commit -q -m "c1: app v1"

echo "v2" > app.txt
git add app.txt
git commit -q -m "c2: app v2"

# Modify app.txt and create a brand-new file, stage both
echo "v3" > app.txt
echo "new" > extra.txt
git add app.txt extra.txt

echo "=== Both staged ==="
git status --short

# Unstage both using path-level reset
git reset -q -- app.txt extra.txt
echo "=== After path-level reset (Index matches HEAD, Worktree untouched) ==="
git status --short
echo "app.txt on disk: $(cat app.txt)"

# Stage v1 of app.txt into Index only without touching disk
git reset -q HEAD~1 -- app.txt
echo "=== After staging HEAD~1 -- app.txt ==="
git status --short
echo "app.txt on disk is still: $(cat app.txt)"
echo "app.txt in Index is: $(git show :app.txt)"
```

## Related Chapters

- [Soft, Mixed, and Hard Reset](01-three-modes-of-reset.md)
- [switch, restore, and checkout](04-switch-restore-checkout.md)
- [Unstaging](../01-commits-and-history/04-unstaging.md)
