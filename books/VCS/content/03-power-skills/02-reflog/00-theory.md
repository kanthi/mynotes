---
title: Theory
---
# Theory: The Reflog is a Local Journal of Names

Git separates *content* from *names*. Commits, trees, and blobs live in an immutable, content-addressed object database—once written, a commit object cannot be edited or overwritten. Branches, tags, and `HEAD` are mutable pointers (references) that simply hold the object ID (OID) of a commit. The **reflog** is an append-only local journal that records every movement of those pointers over time.

## Why destructive commands rarely destroy commits

Commands like `git reset --hard`, `git commit --amend`, `git rebase`, and `git branch -f` feel destructive because they make commits disappear from `git log`. Under the hood, none of them delete commit objects from `.git/objects/`. Instead, they overwrite a 40-byte pointer:

- `git commit --amend` writes a *new* commit object with the updated message or tree and moves the branch pointer to it. The original commit remains in the object store.
- `git rebase` replays commits onto a new base, creating brand-new commit objects, and then moves the branch pointer from the old tip to the new tip.
- `git reset --hard HEAD~3` moves the branch pointer backward three commits and updates the working tree and index. Those three commits are no longer reachable from the branch, but they still exist on disk.

Without a reflog, finding an unreachable commit would require scanning the entire object database with `git fsck --unreachable` and inspecting raw commit timestamps. With the reflog, Git records the exact `old-oid -> new-oid` transition, timestamp, and command reason every time a reference changes.

## Reflogs are strictly local state

Unlike commits, trees, and tags, reflogs are **never** transferred over the network:

- `git push` does not upload your reflog.
- `git fetch` and `git clone` do not download a remote server's reflog.
- Each clone maintains its own independent journal of what happened in *that* working copy.

This locality explains why `HEAD@{2}` on your laptop means something completely different from `HEAD@{2}` on a teammate's machine or a CI runner. On a CI runner that performs a fresh `git clone`, the reflog starts with a single `clone: from ...` entry.

> [!NOTE]
> By default, `core.logAllRefUpdates` is enabled (`true`) for non-bare repositories (normal working clones) and disabled (`false`) for bare repositories (`.git` servers). On a self-hosted Git server where you want an audit log of force-pushes, you must explicitly set `git config core.logAllRefUpdates always`.

## Dual-journal architecture: HEAD vs. branches

Git maintains separate reflog streams for `HEAD` and for each branch or remote-tracking ref:

- **The `HEAD` reflog** records every movement of your active checkout: switching branches (`checkout`, `switch`), committing, amending, resetting, rebasing, and detaching `HEAD`. It is the chronological timeline of *where your working directory has been*.
- **A branch reflog** (such as `refs/heads/main`) records only movements of that specific branch pointer—commits made while on `main`, fast-forward pulls, merges, resets, and rebases of `main`. Switching away from `main` to `feature` updates `HEAD`'s reflog, not `main`'s reflog.

This distinction matters during recovery. Deleting a branch with `git branch -D feature` deletes both the branch pointer and `feature`'s own reflog, but every commit you checked out or created on `feature` remains recorded in the `HEAD` reflog.

## Storage across ref backends

Regardless of which reference backend a repository uses, the `git reflog` interface is identical, while the underlying storage differs:

- **`files` backend**: Reflogs are plain text files stored under `.git/logs/` mirroring the `.git/refs/` hierarchy (`.git/logs/HEAD`, `.git/logs/refs/heads/main`, `.git/logs/refs/remotes/origin/main`).
- **`reftable` backend**: Reflog entries are stored as binary `log` records alongside `ref` records inside `.git/reftable/*.ref` tables, queried exclusively through Git commands rather than reading `.git/logs/`.

Because the reflog pins unreachable commits in the object store until its entries expire (covered in [The 30-Day Safety Window](03-thirty-day-window.md)), the reflog acts as both a navigation history and the primary garbage-collection safety net for local Git workflows.
