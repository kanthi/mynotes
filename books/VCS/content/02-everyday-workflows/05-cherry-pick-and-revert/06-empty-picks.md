---
title: Empty Picks and --skip
---

# Empty Picks and --skip

A cherry-pick becomes empty whenever applying the target commit's diff onto `HEAD` produces a tree identical to `HEAD`. Rather than silently creating a no-op commit or silently dropping history, Git halts and asks you to choose whether to skip the commit or record an explicit empty commit.

## Why a Cherry-Pick Becomes Empty

An empty cherry-pick occurs in three situations:

1. **The change is already present on the target branch.** Another commit on the target branch previously introduced the exact same lines (for example, a hotfix landed independently on both `main` and `release/2.4`).
2. **Conflict resolution reverted the incoming change.** During a three-way merge conflict, you chose `HEAD`'s version for every conflicting hunk, leaving the index identical to `HEAD`.
3. **The original commit was created with `--allow-empty`.** Some teams use empty commits as CI triggers or release markers; by default, `git cherry-pick` refuses to replay an initially empty commit unless instructed otherwise.

When Git detects an empty result, it leaves `CHERRY_PICK_HEAD` active and prints:

```text
The previous cherry-pick is now empty, possibly due to conflict resolution.
If you wish to commit it anyway, use:

    git commit --allow-empty

Otherwise, please use 'git cherry-pick --skip'
```

## Choosing Between `--skip`, `--allow-empty`, and `--empty`

Modern Git (2.45+, including Git 2.56) provides explicit flags for both single picks and automated backport scripts:

| Action / Flag | Behavior | When to Use |
| :--- | :--- | :--- |
| `git cherry-pick --skip` | Drops the current empty commit and advances the sequencer | The patch is already on the target branch or was intentionally superseded |
| `git commit --allow-empty` + `git cherry-pick --continue` | Records an empty commit during an interactive pause | You need the commit message/`-x` trailer in history even with zero diff |
| `git cherry-pick --empty=drop <range>` | Automatically skips commits that become empty | Automated backport scripts where redundant patches should be ignored |
| `git cherry-pick --empty=keep <range>` | Automatically preserves commits that become empty | Audit pipelines requiring 1:1 commit correspondence across branches |
| `git cherry-pick --empty=stop <range>` | Halts on empty commits (the default) | Interactive backports where an empty pick may signal a mistake |
| `git cherry-pick --allow-empty <commit>` | Preserves commits that were **originally** empty | Replaying CI-trigger or marker commits without pausing |

> [!TIP]
> The older `--keep-redundant-commits` flag is deprecated in current Git releases. Use `--empty=keep` in new scripts and documentation.

## Runnable Example: Handling an Empty Pick in a Range

This example reproduces an already-applied hotfix on a release branch, shows how `git cherry-pick` pauses, and resolves the sequence cleanly with `--skip`.

```bash
set -euo pipefail
WORK=$(mktemp -d)
cd "$WORK"

git init -b main
git config user.name "Dev"
git config user.email "dev@example.com"

printf "timeout=5\n" > config.ini
git add config.ini && git commit -m "chore: initial config"
git branch release/2.0

# Hotfix lands on main first
printf "timeout=30\n" > config.ini
git add config.ini && git commit -m "fix: raise timeout to 30s"
C1=$(git rev-parse HEAD)

# Follow-up logging commit on main
printf "log=info\n" >> config.ini
git add config.ini && git commit -m "chore: enable info logging"
C2=$(git rev-parse HEAD)

# Meanwhile, someone already applied the timeout fix directly on release/2.0
git switch release/2.0
printf "timeout=30\n" > config.ini
git add config.ini && git commit -m "hotfix: set timeout=30"

# Picking C1..C2 (using C1^..C2) hits an empty pick on C1
if ! git cherry-pick -x "${C1}^..${C2}"; then
  git status
  git cherry-pick --skip
fi

git log --oneline -n 3
```

`git status` confirms `You are currently cherry-picking commit ...` with `nothing to commit, working tree clean`. Running `git cherry-pick --skip` discards the redundant `C1` pick and immediately applies `C2` (`chore: enable info logging`) with its `-x` trailer.

## Failure Modes

- **Running `--abort` instead of `--skip`:** `git cherry-pick --abort` cancels the **entire** range operation and rolls back every commit already applied in that sequence. If only the current commit is redundant, always use `--skip`.
- **Using `git reset` to clear an empty pick:** Manually running `git reset` clears the index but leaves `.git/CHERRY_PICK_HEAD` and `.git/sequencer/` behind, causing the next `cherry-pick` or `rebase` to fail until you run `git cherry-pick --quit` or `--abort`.
- **Masking a wrong-branch pick with `--empty=drop`:** In automated scripts, `--empty=drop` will silently skip a commit if you accidentally picked a commit whose change already exists in a different form. Prefer `--empty=stop` during manual backports so you verify *why* the diff vanished.

> [!CAUTION]
> Never use `git commit --allow-empty` blindly to "make the error go away." An unexpected empty commit in `git log` confuses `git bisect` and release-note generators; only keep an empty commit when an explicit audit record or marker is required.
