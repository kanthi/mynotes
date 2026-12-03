---
title: Comparing Branches
---

# Comparing Branches

Comparing two branches in Git means answering one of three distinct questions: what commits exist on one branch and not the other, what file changes a branch introduces relative to where it forked, or how two rewritten versions of the same branch differ. Git uses two-dot (`A..B`) and three-dot (`A...B`) range syntax for the first two, and **inverts their meaning** between `git log` and `git diff`.

## Two-Dot vs. Three-Dot Semantics: `log` vs. `diff`

Memorize this asymmetry—confusing `A..B` with `A...B` in `git diff` is one of the most frequent mistakes in code review scripting:

| Command | `A..B` (Two Dots) | `A...B` (Three Dots) |
| --- | --- | --- |
| `git log` | Commits reachable from `B`, excluding those reachable from `A` | Symmetric difference: commits in `A` or `B`, excluding their merge base(s) |
| `git diff` | Direct tree comparison between tip `A` and tip `B` | Tree comparison from `merge-base(A, B)` to tip `B` |

```text
      C1 --- C2 --- C3   (main)
     /
A -- B
      \
       F1 --- F2         (feature)
```

In this graph, `B` is `merge-base(main, feature)`:

- `git log main..feature` lists `F1`, `F2`.
- `git log main...feature` lists `C1`, `C2`, `C3`, `F1`, `F2`.
- `git diff main..feature` compares tree `C3` against tree `F2` (so changes made in `C1..C3` on `main` show up as *removals* in the diff).
- `git diff main...feature` compares tree `B` against tree `F2` (showing **only** what `feature` changed—this is the diff shown by GitHub and GitLab pull requests).

> [!IMPORTANT]
> To see what a feature branch actually changes without noise from newer commits on `main`, use `git diff main...feature` (three dots). To see what `main` has that `feature` does not, reverse the order: `git diff feature...main` or `git log feature..main`.

### Omitting `HEAD` in Ranges

Either side of `..` or `...` defaults to `HEAD` when omitted:

```bash
git log origin/main..          # commits on HEAD not yet on origin/main
git diff origin/main...        # changes introduced by HEAD since branching from origin/main
```

## Filtering Rebased or Cherry-Picked Commits

When commits from `feature` have been cherry-picked onto `main`, they have different commit hashes even though their patches are identical. `git log main..feature` will still list them.

Use `--cherry-pick` with `--left-right` and three-dot syntax to compare patch IDs and hide equivalent commits:

```bash
git log --oneline --left-right --cherry-pick main...feature
```

Output markers:

- `<` — commit exists only on the left side (`main`)
- `>` — commit exists only on the right side (`feature`)
- Equivalent patches on both sides are omitted

For a quick scriptable summary without formatting, `git cherry` prints `-` for commits already applied upstream (by patch ID) and `+` for commits unique to the topic branch:

```bash
git cherry -v main feature
# - 8f3a1c2 fix: handle empty header   (already in main under another SHA)
# + 4b9d0e1 feat: add rate limiter     (not yet in main)
```

## Comparing Rewritten Branches with `git range-diff`

After rebasing, squashing, or amending commits on a topic branch, `git diff` against the old tip shows nothing if the final code is identical, or mixes rebase conflict resolutions with intentional edits. `git range-diff` matches commits across two series by message and patch similarity, then diffs the *patches themselves*.

```bash
# Compare the previous reflog position of feature against the newly rebased feature
git range-diff origin/main..feature@{1} origin/main..feature
```

If the upstream base also moved between the two versions, supply the two explicit ranges:

```bash
git range-diff old-base..feature-v1 new-base..feature-v2
```

`git range-diff` prefixes each commit pair with one of four status markers:

- `=` — commit and patch are identical
- `!` — commit matched, but the patch or commit message changed (shows a diff of diffs)
- `-` — commit was dropped in the new series
- `+` — commit was added in the new series

## Checking Ancestry and Merge Status in Scripts

Avoid parsing human-oriented `git branch --merged` output in automation when exact ref ancestry is required. Use `git merge-base --is-ancestor`, which communicates via exit code (`0` if true, `1` if false, `>1` on invalid ref):

```bash
if git merge-base --is-ancestor feature origin/main; then
  echo "All commits on feature are reachable from origin/main"
fi
```

For interactive inspection of branch status relative to `main`:

```bash
git branch --merged origin/main       # branches whose tips are ancestors of origin/main
git branch --no-merged origin/main    # branches with unmerged commits
git branch --contains <commit-sha>    # branches whose history includes <commit-sha>
```

## Runnable Example: `..` vs. `...` and `range-diff`

```bash
#!/usr/bin/env bash
set -euo pipefail

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
cd "$TMP"

git init -b main -q
git config user.email "dev@example.com"
git config user.name "Dev"

echo "base" > shared.txt
git add shared.txt && git commit -qm "base"

git switch -c feature -q
echo "feature-line" > feat.txt
git add feat.txt && git commit -qm "feat: add feat.txt"

git switch main -q
echo "main-line" > main_only.txt
git add main_only.txt && git commit -qm "main: add main_only.txt"

echo "=== git diff main..feature (tip-to-tip: includes main_only.txt deletion!) ==="
git diff --stat main..feature

echo "=== git diff main...feature (merge-base to feature: PR view) ==="
git diff --stat main...feature

echo "=== git log --left-right --oneline main...feature ==="
git log --left-right --oneline main...feature
```

## Failure Modes

- **Multiple merge bases (criss-cross merges)**: When two branches have merged back and forth in different orders, `git merge-base A B` can have *more than one* best common ancestor (`git merge-base --all A B`). In that case, `git diff A...B` picks one merge base and warns `warning: refname ...` or produces unexpected diffs; inspect `git merge-base --all A B` to confirm a single common ancestor.
- **Squash-merges fool `..` and `--merged`**: If `feature` was squash-merged into `main` via a pull request, its original commits are *not* ancestors of `main`. `git log main..feature` still lists every commit on `feature`, and `git cherry` fails to match because the squashed commit combines multiple patches into one.
- **Orphan branches have no merge base**: `git diff main...orphan` fails because `merge-base` does not exist; use two-dot `git diff main..orphan` instead.
