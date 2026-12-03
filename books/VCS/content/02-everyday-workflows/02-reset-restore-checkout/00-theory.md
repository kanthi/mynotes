---
title: Theory
---
# Theory: Reset Moves Names; Restore Copies Bytes; Revert Adds a Commit

Every undo operation in Git acts on one or more of three distinct storage locations—the **commit graph** (plus branch pointers and `HEAD`), the **Index** (staging area), and the **Working Tree** (files on disk). Confusion and data loss happen when a command moves a branch pointer when you only meant to copy bytes, or overwrites working-tree bytes when you only meant to unstage.

## The Three Operations Compared

| Operation | Commit Graph & Branch Ref | Index (Staging Area) | Working Tree (Disk) | Safe on Shared Branches? |
| :--- | :--- | :--- | :--- | :--- |
| `git reset` | Moves current branch ref (and `HEAD`) | Optional (`--mixed` / `--hard`) | Optional (`--hard`) | No (rewrites history) |
| `git restore` | Never touched | Optional (`--staged`) | Optional (`--worktree`) | Yes (local bytes only) |
| `git revert` | Adds a new inverse commit | Updated to match inverse | Updated to match inverse | Yes (appends history) |
| `git switch` | Moves `HEAD` to another branch | Updated to target branch | Updated to target branch | Yes (navigation only) |

The core rule is simple:

- **Reset** moves names (the branch pointer `HEAD` points to) and optionally syncs the Index and Working Tree to match that new target.
- **Restore** copies bytes from a commit or the Index into the Index or Working Tree without moving any branch pointer or `HEAD`.
- **Revert** computes the inverse patch of an existing commit and records a brand-new commit on top of the current branch.

## How the Three Trees Interact

When you sit on branch `main` at commit `C2`, `HEAD` is a symbolic reference pointing to `refs/heads/main`, which points to `C2`.

```text
HEAD ──▶ refs/heads/main ──▶ [ C2 ]   (Commit Graph)
                                │
                          [  Index  ]  (Staged snapshot)
                                │
                          [ Worktree ] (Files on disk)
```

Each command alters a specific boundary:

1. **`git reset --soft C1`**: moves `refs/heads/main` from `C2` to `C1`. The Index and Working Tree stay at `C2`. Running `git status` shows the differences between `C1` and `C2` as staged changes ready to commit.
2. **`git reset --mixed C1`** (default): moves `refs/heads/main` to `C1` and replaces the Index with `C1`'s tree. The Working Tree stays at `C2`, so `C1..C2` changes appear as unstaged modifications.
3. **`git reset --hard C1`**: moves `refs/heads/main` to `C1`, replaces the Index with `C1`'s tree, and overwrites tracked files in the Working Tree with `C1`'s bytes.
4. **`git restore --staged <file>`**: copies `<file>` from `HEAD` into the Index. `HEAD`, branch refs, and the Working Tree are untouched.
5. **`git restore <file>`**: copies `<file>` from the Index into the Working Tree. `HEAD`, branch refs, and the Index are untouched.
6. **`git revert C2`**: leaves `C2` in history, applies the inverse of `C1..C2` to the Working Tree and Index, and creates `C3` whose parent is `C2`.

> [!CAUTION]
> Git's reflog tracks every movement of `HEAD` and branch refs, so `git reset` at the commit level is almost always recoverable for 30–90 days. By contrast, uncommitted edits in the Working Tree are **not** stored in the object database; overwriting them with `git reset --hard` or `git restore <file>` destroys those bytes permanently.

## Why Git Split `checkout` into `switch` and `restore`

Prior to Git 2.23, `git checkout` performed two unrelated jobs: switching branches (moving `HEAD`) and restoring files (copying bytes from a commit or the Index into the Working Tree). That overloading created two recurring failure modes:

- **Name collision ambiguity:** If a branch and a file shared the name `release`, `git checkout release` silently preferred the branch rather than restoring the file, or required `--` disambiguation.
- **Accidental destructive overwrites:** A typo or missing argument turned a branch-switch command into a file-overwrite command with no confirmation prompt.

Modern Git workflows (2.23 through 2.56+) separate these responsibilities cleanly:

- Use `git switch` exclusively to move `HEAD` between branches or detach `HEAD` (`--detach`).
- Use `git restore` exclusively to copy file bytes into the Index (`--staged`) or Working Tree (`--worktree`).

`git checkout` remains supported for backward compatibility in existing scripts, but `switch` and `restore` eliminate ambiguity by design.

## Choosing the Right Undo Tool

When deciding how to undo work, answer two questions first: **Has the commit been pushed to a shared branch?** and **Do you want to keep the changes in your working tree?**

- **Uncommitted, unstaged edit you want to discard:** `git restore <file>`
- **Staged edit you want to keep on disk but unstage:** `git restore --staged <file>`
- **Local unpushed commit(s) you want to re-craft:** `git reset --soft HEAD~1` (keep staged) or `git reset HEAD~1` (unstage)
- **Local unpushed commit(s) you want to erase completely:** `git reset --hard HEAD~1`
- **Commit already pushed to a shared branch (`main`, `release/*`):** `git revert <sha>`

## Common Failure Modes

- **Rewriting shared history with `git reset`:** Resetting a branch that teammates have already pulled forces everyone else to rebase or recreate their local branches when you force-push. Use `git revert` on shared branches.
- **Confusing `git reset <path>` with `git reset <commit>`:** Passing a file path to `git reset` never moves `HEAD`; it only copies that path from `HEAD` (or `<tree-ish>`) into the Index.
- **Assuming `reset --hard` deletes untracked files:** `git reset --hard` only resets tracked files present in the Index or target tree. Untracked files remain on disk unless explicitly removed with `git clean`.

## Related Chapters

- [Three-Tree Architecture](../../01-git-foundations/01-mental-model/03-three-tree-model.md)
- [Soft, Mixed, and Hard Reset](01-three-modes-of-reset.md)
- [Restore, Reset, and Revert](02-restore-vs-reset-vs-revert.md)
