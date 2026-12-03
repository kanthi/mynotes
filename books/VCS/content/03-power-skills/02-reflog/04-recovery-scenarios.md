---
title: Recovery Scenarios
---
# Recovery Scenarios

When a local Git operation goes wrong, the safest rule is **inspect first, branch second, reset last**. Never run a second `git reset --hard` blindly while trying to undo the first one—create a temporary verification branch or inspect `git diff` against the candidate commit so you do not compound the mistake.

## Scenario 1: Undoing a botched git reset --hard

You ran `git reset --hard HEAD~3` (or `git reset --hard origin/main`) and wiped out local commits.

```bash
# 1. Check the HEAD reflog for the commit right before the reset
git reflog -n 5

# 2. Inspect the lost commit without moving HEAD
git log --oneline -n 5 HEAD@{1}

# 3. Restore the current branch to the pre-reset commit
git reset --hard HEAD@{1}
```

If you also had **staged** (added via `git add`) but uncommitted changes when `git reset --hard` ran, those file contents were written as blob objects into `.git/objects/` even though no commit exists for them. Recover them with `git fsck`:

```bash
# Find dangling blobs created by git add before the reset
git fsck --lost-found
# Inspect files written under .git/lost-found/other/
ls -lt .git/lost-found/other/ | head -n 10
```

## Scenario 2: Aborting or undoing a broken rebase

After `git rebase main` finishes with bad conflict resolutions, you want the exact pre-rebase branch state back. Git records `ORIG_HEAD` right before rewriting a branch, and also logs `rebase (start)` in the reflog:

```bash
# Option A: If no other rebase/merge/reset ran since the rebase
git reset --hard ORIG_HEAD

# Option B: Safer when multiple commands ran afterward—find the exact pre-rebase OID
git reflog show feature/payments | grep -E "rebase \(start\)|commit" -B 1 -A 1
git reset --hard <pre-rebase-oid>
```

If you are still *in the middle* of a rebase and want out, do not use `reset --hard`—run `git rebase --abort` so Git cleanly restores `HEAD` and `.git/rebase-merge/`.

## Scenario 3: Reverting an accidental git commit --amend

You ran `git commit --amend` and accidentally overwrote the previous commit's message or folded unwanted staged changes into it.

```bash
# HEAD@{1} is the original commit before --amend replaced it
git log --stat -n 2 HEAD@{1}

# Soft-reset keeps your working tree and index intact while restoring the original commit
git reset --soft HEAD@{1}
```

Using `--soft` lets you keep any edited files staged so you can re-commit them separately instead of losing the new work you intended to add.

## Scenario 4: Rescuing a dropped or cleared stash

`git stash drop` or `git stash clear` removes the `refs/stash` pointer, leaving the stash commit dangling. Because every stash is a merge commit whose message starts with `WIP on <branch>:` or `On <branch>:`, you can locate it via `git fsck`:

```bash
# Find all unreachable commits and display their graph/subjects
git log --graph --oneline --no-walk \
  $(git fsck --unreachable 2>/dev/null | awk '$2 == "commit" {print $3}') \
  | grep -E "WIP on |On " -A 2 -B 1
```

Once you find the stash commit hash `<stash-oid>`, inspect its diff and apply it:

```bash
git show --stat <stash-oid>
git stash apply <stash-oid>
```

## Scenario 5: Commits lost on a detached HEAD

You made two commits while on a detached `HEAD` (for example, after checking out a tag or remote branch directly) and then ran `git switch main`, leaving those commits with no branch name.

```bash
# Find the detached commits right before switching back to main
git reflog -n 10
# Look for: checkout: moving from <detached-oid> to main

# Save them onto a new branch without disturbing main
git branch rescue-work <detached-oid>
```

You can then `git cherry-pick` or `git merge rescue-work` into `main` cleanly.

## What the reflog cannot recover

The reflog only protects **committed snapshots** (and `git add` creates loose blobs for staged files). Git cannot recover data that never entered `.git/objects/`:

- **Untracked files** deleted by `git clean -fd` or overwritten by `rm`.
- **Unstaged working-tree edits** overwritten by `git checkout -- <file>`, `git restore <file>`, or `git reset --hard`.
- **Commits from a deleted local clone** where `.git/` itself was removed.
- **Force-pushed remote commits** you never fetched into your local clone (check the hosting platform's pull-request reflog or audit API instead).

> [!CAUTION]
> Before running any recovery command (`reset --hard`, `cherry-pick`, or `stash apply`), commit or stash any current dirty working-tree changes—or create a safety tag `git tag backup-before-recovery`—so an unexpected conflict never overwrites uncommitted work.
