---
title: Recover Deleted Branches
---
# Recover Deleted Branches

Deleting a branch with `git branch -d` or `git branch -D` removes two things: the branch pointer (`refs/heads/<name>`) and that branch's own reflog (`logs/refs/heads/<name>`). Running `git reflog show <deleted-branch>` immediately fails with `fatal: ambiguous argument '<deleted-branch>': unknown revision`. Recovery works because the `HEAD` reflog—and, if the commits are still in the object store, `git fsck`—retains the commit IDs even after the branch name is gone.

## Recovering a branch you previously checked out

If you ever checked out, committed on, or merged from the deleted branch in this clone, its tip commit appears in `git reflog show HEAD`.

1. Search the `HEAD` reflog for the branch name or commit message:

```bash
git reflog show HEAD --date=iso | grep -E "feature/auth|commit" -C 2
```

Sample output:

```text
9c4a112 HEAD@{2026-03-28 14:12:05 +0000}: checkout: moving from feature/auth to main
e3b0c44 HEAD@{2026-03-28 14:11:40 +0000}: commit: handle OAuth token refresh
4f8d210 HEAD@{2026-03-28 13:55:12 +0000}: checkout: moving from main to feature/auth
```

Here, `9c4a112` (the entry right at `moving from feature/auth to main`) is the exact commit `feature/auth` pointed to when you left it, and `e3b0c44` is the commit right before that.

2. Inspect the candidate commit before recreating the branch:

```bash
git log --oneline -n 5 9c4a112
git show --stat 9c4a112
```

3. Recreate the branch at that commit without checking it out first, or switch directly to it:

```bash
# Recreate in place
git branch feature/auth 9c4a112

# Or recreate and check out immediately
git switch -c feature/auth 9c4a112
```

> [!TIP]
> When `git branch -D <name>` deletes a branch, it prints the deleted tip hash to your terminal: `Deleted branch feature/auth (was 9c4a112).` If that output is still in your terminal scrollback, you can restore immediately with `git branch feature/auth 9c4a112`.

## Recovering a branch you never checked out

If you created a branch at another commit (`git branch experiment origin/some-pr`), fetched a branch without checking it out, and then deleted it, `HEAD`'s reflog never recorded its tip. Provided garbage collection has not pruned the objects yet, you can locate the dangling tip commit with `git fsck`:

```bash
# List all unreachable commits not referenced by any branch, tag, or reflog
git fsck --unreachable --no-reflogs | awk '$2 == "commit" {print $3}'
```

Inspect those unreachable commits sorted by committer date so the most recent work appears first:

```bash
git log --no-walk --date=iso --format="%h %cd %s" \
  $(git fsck --unreachable --no-reflogs 2>/dev/null | awk '$2 == "commit" {print $3}') \
  | sort -k2,3 -r | head -n 20
```

Once you identify the commit hash `<oid>`, inspect its ancestry with `git log --oneline -n 10 <oid>` and restore the branch with `git branch <name> <oid>`.

## Recovering deleted remote-tracking or upstream branches

If you deleted a local branch whose upstream still exists on the remote, recreate it directly from the remote-tracking ref:

```bash
git fetch origin
git switch -c feature/auth origin/feature/auth
```

If someone deleted the branch on the remote *and* you still have `origin/feature/auth` locally, do **not** run `git fetch --prune` (or `git remote prune origin`) until you rescue the commit:

```bash
# Check if the remote-tracking ref still exists locally
git rev-parse --verify refs/remotes/origin/feature/auth

# Push it back to the remote or create a local branch from it
git branch feature/auth origin/feature/auth
git push -u origin feature/auth
```

> [!WARNING]
> Running `git fetch --prune` deletes local `refs/remotes/origin/*` refs and their reflogs when the corresponding branch is missing on the remote. Check `git reflog show HEAD` or `git fsck --unreachable --no-reflogs` if `--prune` already ran.

## Preventing accidental loss

- Prefer `git branch -d` (lowercase) over `git branch -D`: `-d` refuses to delete a branch whose commits are not reachable from its upstream or `HEAD`.
- Before deleting a long-lived spike branch you might want next quarter (beyond the 30-day reflog window), archive it as a single self-contained file with `git bundle create spike-auth.bundle main..feature/auth` or tag it under `refs/archive/`.
