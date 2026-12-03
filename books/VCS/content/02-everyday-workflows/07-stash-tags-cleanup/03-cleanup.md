---
title: Cleanup Commands
---

# Cleanup Commands

A Git repository accumulates three distinct kinds of clutter over time: untracked and ignored files in the working tree, stale local and remote-tracking branches, and unreferenced objects in `.git/objects/`. Each layer has dedicated cleanup commands with different safety guarantees.

## Working Tree Cleanup with `git clean`

`git clean` removes untracked files from the working directory. Because untracked files are not stored in Git's object database, deleting them with `git clean` is permanent—there is no reflog entry to recover them.

Always run a dry run with `-n` (`--dry-run`) before deleting anything:

```bash
# Preview untracked files that would be deleted
git clean -nd

# Remove untracked files (-f) and untracked directories (-d)
git clean -fd
```

| Flag | Meaning | Typical Use |
| :--- | :--- | :--- |
| `-n` / `--dry-run` | Show what would be removed without deleting | Mandatory first check |
| `-f` / `--force` | Required to actually delete files (unless `clean.requireForce` is `false`) | Executing cleanup |
| `-d` | Recurse into untracked directories | Removing generated folders |
| `-x` | Remove ignored files as well as untracked files | Full clean-slate rebuild |
| `-X` | Remove **only** ignored files, keeping untracked files | Resetting build artifacts without losing new source files |

> [!CAUTION]
> Never run `git clean -fdx` blindly in a project that stores local secrets in `.env` or IDE credentials in ignored directories. Use `git clean -ndX` first to verify whether `.env` or local configs would be wiped, or use `-e !.env` to exclude specific patterns.

### Nested Repositories

If an untracked directory contains its own `.git` directory (for example, a vendored clone), `git clean -fd` skips it for safety. Passing `-ff` forces deletion of nested repositories as well.

## Pruning Branches and Remote-Tracking Refs

When branches are merged and deleted on the remote host (GitHub, GitLab, Gitea), local remote-tracking refs (`origin/*`) and local topic branches remain behind.

### Pruning Stale Remote-Tracking Refs

```bash
# Fetch updates and delete local origin/* refs that no longer exist on origin
git fetch --prune

# Enable automatic pruning on every fetch and pull
git config --global fetch.prune true
```

To inspect what would be pruned without fetching objects:

```bash
git remote prune origin --dry-run
```

### Removing Merged Local Branches

List branches whose commits are already reachable from `main`, then delete them safely with `-d` (which refuses to delete unmerged branches):

```bash
# Preview merged branches excluding main and the current branch
git branch --merged main | grep -vE '^\*|^\s*(main|master)$'

# Delete merged branches safely
git branch --merged main | grep -vE '^\*|^\s*(main|master)$' | xargs -r git branch -d
```

> [!NOTE]
> Repositories that use **Squash and Merge** on pull requests create a new commit on `main` whose history does not reference the feature branch's commits. For squash-merged branches, `git branch --merged` will not list them and `git branch -d` will refuse to delete them; verify the PR is merged and use `git branch -D <branch>`.

## Object Database Maintenance: `git maintenance` vs `git gc`

Git stores new objects as loose files and periodically packs them into delta-compressed packfiles. Historically, developers ran `git gc` manually or let Git trigger `git gc --auto` synchronously during commands.

In modern Git (2.30+ through 2025–2026), **`git maintenance`** replaces manual `git gc` for day-to-day repositories. It schedules incremental background tasks via `systemd` timers (Linux), `launchd` (macOS), or `cron` without blocking interactive commands:

```bash
# Register the current repository for scheduled background maintenance
git maintenance start

# Run maintenance tasks immediately (prefetch, commit-graph, loose-objects, incremental-repack)
git maintenance run
```

`git maintenance` keeps `commit-graph` files up to date (accelerating `git log --graph` and `git merge-base`) and repacks loose objects incrementally without rewriting massive existing packfiles.

### Manual `git gc`

Reserve `git gc` for one-off deep repacks or reclaiming disk space after rewriting history:

```bash
# Standard garbage collection (respects the default 2-week grace period)
git gc

# Aggressive repack (high CPU/RAM cost; use rarely)
git gc --aggressive
```

## Failure Modes

### Premature Object Pruning (`--prune=now`)

By default, Git retains unreachable objects for **14 days** (`gc.pruneExpire = 2.weeks.ago`) and keeps reflog entries for **30 to 90 days**. Running `git gc --prune=now` immediately destroys every unreachable commit, stash, and reset snapshot. If you discover an hour later that a `git reset --hard` discarded needed work, recovery via `git reflog` or `git fsck` becomes impossible.

### Cleaning Working Files When You Meant `git restore`

`git clean` affects **untracked** files only; it never reverts modifications to tracked files. To discard changes in tracked files, use `git restore .` (or `git restore --staged --worktree .` to clear both the index and working tree).
