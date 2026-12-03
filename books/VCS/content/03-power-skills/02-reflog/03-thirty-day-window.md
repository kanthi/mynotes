---
title: The 30-Day Safety Window
---
# The 30-Day Safety Window

Unreachable commits do not vanish when you run `git reset --hard` or `git rebase`. They remain recoverable because Git protects them with a **two-stage garbage collection clock**: reflog expiration (`gc.reflogExpireUnreachable`, 30 days by default) followed by loose-object pruning (`gc.pruneExpire`, 2 weeks by default). Understanding how these two timers interact prevents both premature data loss and failed secret-purging operations.

## How the two-stage GC clock works

When `git gc` (or `git maintenance run --task=gc`) runs, it determines which objects in `.git/objects/` are reachable. Reachability does not stop at branches and tags—Git also treats **every commit referenced by any unexpired reflog entry** as reachable.

```text
Day 0: git reset --hard HEAD~2 (2 commits become unreachable from branches)
  |
  |-- Days 0..30: Commits are STILL referenced by HEAD@{n} / branch@{n}
  |     -> git gc keeps them (protected by gc.reflogExpireUnreachable = 30.days)
  |
Day 30: git reflog expire drops the unreachable reflog entries
  |
  |-- Commits are now truly dangling (no branch, tag, or reflog points to them)
  |
  |-- Loose objects younger than gc.pruneExpire (2.weeks.ago) are still spared;
  |   objects older than 14 days (already 30+ days old) are deleted immediately!
```

Two distinct configuration keys govern reflog expiration:

| Config key | Default | Applies to |
| :--- | :--- | :--- |
| `gc.reflogExpire` | `90.days.ago` | Reflog entries whose commit **is** reachable from the ref's current tip |
| `gc.reflogExpireUnreachable` | `30.days.ago` | Reflog entries whose commit is **not** reachable from the ref's current tip |
| `gc.pruneExpire` | `2.weeks.ago` | Truly dangling objects not referenced by any ref or reflog |

Because `gc.reflogExpireUnreachable` defaults to 30 days, a commit abandoned by `rebase` or `reset --hard` stays pinned by the reflog for 30 days. Once `git reflog expire` removes that reflog entry on day 30, the commit object's filesystem modification time is already older than 2 weeks (`gc.pruneExpire`), so the very next `git gc` / `git prune` deletes it immediately.

> [!IMPORTANT]
> If you pack objects into a packfile via `git gc` while a reflog entry still points to an unreachable commit, that commit is placed in the packfile and inherits the packfile's mtime. When the reflog entry expires later, `git repack -Ad` ejects unreachable objects back to loose files (or drops them if older than `gc.pruneExpire`).

## Background maintenance vs. manual GC

Modern Git (2.30+ through 2.56+) replaces legacy foreground `git gc --auto` pauses with scheduled background maintenance via `git maintenance start`. Running `git gc` manually still triggers both `git reflog expire --all` and `git prune`, whereas `git maintenance` splits them into incremental tasks (`loose-objects`, `incremental-repack`, `pack-refs`, and `gc` if configured).

Inspect your current expiration settings across all config layers:

```bash
git config --show-origin --get-regexp 'gc\.(reflogExpire|pruneExpire)'
```

## Extending the window for forensics

On shared CI build caches or high-churn developer machines where you want longer local recovery guarantees, extend the thresholds globally or per ref pattern:

```bash
# Keep all reflog entries for 180 days, unreachable entries for 90 days
git config --global gc.reflogExpire "180.days.ago"
git config --global gc.reflogExpireUnreachable "90.days.ago"

# Never expire reflogs for a critical release branch
git config "gc.refs/heads/release/*.reflogExpire" "never"
```

## Shrinking the window when purging secrets

A common mistake after rewriting history with `git filter-repo` to remove a leaked API key is running `git gc --prune=now` by itself and assuming the secret is gone from disk. Because your local reflog still points to the pre-rewrite commits, `git gc --prune=now` **refuses to delete them**.

To permanently purge unreachable objects from a local clone immediately, you must expire all reflog entries first and then prune:

```bash
# 1. Verify no backup branches or tags still point to the old history
git for-each-ref

# 2. Expire all reflog entries immediately (reachable and unreachable)
git reflog expire --expire=now --expire-unreachable=now --all

# 3. Repack and prune all now-dangling objects immediately
git gc --prune=now --aggressive
```

> [!CAUTION]
> Running `git reflog expire --expire=now --all` wipes your entire local undo history across every branch. Only run it when intentionally sanitizing a repository or reclaiming disk space after verifying that the current branch tips are complete.
