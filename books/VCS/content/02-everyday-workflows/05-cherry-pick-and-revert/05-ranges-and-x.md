---
title: 'cherry-pick ranges and -x: record where a patch came from'
---

# cherry-pick ranges and -x: record where a patch came from

Backporting a multi-commit fix from `main` to a long-lived release branch requires copying a contiguous slice of history while preserving a verifiable link back to the original commits. Passing a revision range to `git cherry-pick` replays each commit in topological order onto `HEAD`, and `-x` records the source commit hash directly inside each new commit message.

## How Range Selection Works

`git cherry-pick` accepts any revision range understood by `git rev-list`, most commonly the two-dot range `A..B`. Git interprets `A..B` as the half-open interval `(A, B]`: every commit reachable from `B` that is **not** reachable from `A`.

```text
main:  C1 --- C2 --- C3 --- C4 --- C5
              ^             ^
              A             B

git cherry-pick C2..C4   # replays C3, then C4 (excludes C2)
git cherry-pick C2^..C4  # replays C2, C3, and C4 (includes C2)
```

Because `A..B` excludes `A`, omitting `^` on the left boundary is the most common off-by-one mistake when backporting a feature or bugfix series. You can also pass multiple disjoint commits or ranges in one invocation:

```bash
git cherry-pick C2^..C4 C7 C9..C11
```

Before running a range pick, preview the exact commits Git will replay in the order it will apply them:

```bash
git log --oneline --reverse C2..C4
```

> [!NOTE]
> `git cherry-pick` replays commits oldest-first (the same order as `git log --reverse`), whereas `git log` prints newest-first by default. Always pass `--reverse` when previewing a range so the application order matches what you expect.

## Recording Provenance with `-x`

When a commit is cherry-picked, Git creates a **new** commit object with a different SHA-1/SHA-256 hash because its parent commit, committer timestamp, and possibly its tree differ from the original. Without provenance metadata, release engineers cannot tell whether a commit on `release/2.4` is an exact backport of a commit on `main`.

Passing `-x` appends a standardized line to the new commit's message body:

```text
fix(auth): reject expired refresh tokens

(cherry picked from commit 9f3c2a1b4d8e7f6a5c3b2d1e0f9a8b7c6d5e4f3a)
```

For production backports and regulated environments, combine `-x` with `-s` (`--signoff`) if your repository enforces DCO trailers, and `-S` (`--gpg-sign`) if commit signing is required:

```bash
git cherry-pick -x -s C2^..C4
```

### Checking What Has Already Been Backported

Once commits are cherry-picked onto a release branch, `git cherry` compares patch IDs (normalized diff hashes that ignore commit metadata and line-number shifts) between upstream and the release branch:

```bash
git cherry -v release/2.4 main
```

Lines prefixed with `-` have an equivalent patch already on `release/2.4`; lines prefixed with `+` are still missing. While `git cherry` works by diff matching, `-x` remains essential whenever a conflict forced you to adjust the patch—because an adjusted patch produces a different patch ID, making the `-x` line the only reliable audit trail.

## Sequencer State During Range Picks

When `git cherry-pick` processes more than one commit, it uses Git's sequencer (`CHERRY_PICK_HEAD` plus `.git/sequencer/todo`, `head`, and `opts`). If a commit in the middle of the range conflicts, Git pauses and writes the conflict markers to the working tree.

| Command | Effect on the active sequence |
| :--- | :--- |
| `git cherry-pick --continue` | Commits the resolved index (preserving `-x` metadata) and replays remaining commits |
| `git cherry-pick --skip` | Drops the paused commit and moves to the next item in `.git/sequencer/todo` |
| `git cherry-pick --abort` | Restores `HEAD` and the working tree to the state before `cherry-pick` started |
| `git cherry-pick --quit` | Removes sequencer state without rolling back commits already applied |

> [!WARNING]
> Do not run `git commit` manually in the middle of a conflicting range unless you follow it with `git cherry-pick --continue`. Even better, stage your resolved files with `git add` and run `git cherry-pick --continue` directly so Git preserves the original author, message, and `-x` line.

## Runnable Example: Backporting a Range with `-x`

The following script creates a temporary repository, commits a sequence of changes on `main`, and backports two specific fixes to `release/1.0` with `-x`.

```bash
set -euo pipefail
WORK=$(mktemp -d)
cd "$WORK"

git init -b main
git config user.name "Release Bot"
git config user.email "release@example.com"

echo "v1.0" > VERSION
git add VERSION && git commit -m "chore: release 1.0"
git branch release/1.0

echo "feature-a" > app.txt
git add app.txt && git commit -m "feat: add feature A"

echo "fix-1" >> app.txt
git add app.txt && git commit -m "fix: handle empty config"
FIX1=$(git rev-parse HEAD)

echo "fix-2" >> app.txt
git add app.txt && git commit -m "fix: close idle sockets"
FIX2=$(git rev-parse HEAD)

echo "experimental" > exp.txt
git add exp.txt && git commit -m "feat: experimental parser"

git switch release/1.0
# Apply FIX1 and FIX2 while skipping "feat: add feature A"
git cherry-pick -x "${FIX1}^..${FIX2}"

git log -n 2 --stat
git cherry -v release/1.0 main
```

In `git log -n 2`, both commits on `release/1.0` carry `(cherry picked from commit ...)` pointing to the exact `main` SHAs, and `git cherry -v release/1.0 main` marks both fixes with `-` while leaving `feat: add feature A` and `feat: experimental parser` marked with `+`.

## Failure Modes

- **Fast-forward silently skips `-x`:** If you pass `--ff` alongside `-x` and `HEAD` is already an ancestor of the picked commit, Git fast-forwards the branch pointer instead of creating a new commit. No new commit means no `(cherry picked from commit ...)` line is added. Omit `--ff` when provenance is required.
- **Root commit `A^` error:** Passing `A^..B` fails with `fatal: bad revision` when `A` is the repository's initial commit (it has no parent). To include a root commit, pick `A` explicitly before `A..B`: `git cherry-pick -x A A..B`.
- **Merge commits inside a range:** If `A..B` contains a merge commit, `git cherry-pick` aborts with `commit <hash> is a merge but no -m option was given`. Either exclude merges with `git rev-list --no-merges A..B` or supply `-m 1` if every merge in the range follows first-parent mainline convention.
- **Dangling sequencer state:** Leaving an unresolved `cherry-pick` in `.git/sequencer/` blocks subsequent `cherry-pick`, `revert`, or `rebase` commands. Always finish with `--continue`, `--abort`, or `--quit`.
