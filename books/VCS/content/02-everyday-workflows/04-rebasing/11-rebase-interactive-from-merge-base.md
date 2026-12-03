---
title: Interactive Rebase from the Merge-Base
---

# Interactive Rebase from the Merge-Base

When cleaning up a feature branch with `git rebase -i`, choosing the right base commit determines both which commits appear in your editor and whether you pull in upstream changes. Counting commits manually with `HEAD~N` is fragile; targeting the merge-base gives you an exact boundary for your branch.

## Why `HEAD~N` and `rebase -i main` Fall Short

Consider a feature branch that forked from `main` at commit `M0`:

```text
M0 --- M1 --- M2 (main)
 \
  F1 --- F2 --- F3 (feature)
```

Three common ways engineers invoke interactive rebase behave very differently:

| Command | Commits Edited | New Base | Pulls in `M1..M2`? |
| :--- | :--- | :--- | :--- |
| `git rebase -i HEAD~3` | Last 3 commits | `M0` | No |
| `git rebase -i main` | `M0..F3` | `M2` | Yes |
| `git rebase -i --keep-base main` | `M0..F3` | `M0` | No |
| `git rebase -i $(git merge-base main HEAD)` | `M0..F3` | `M0` | No |

- **`HEAD~N` breaks silently:** Miscounting by one either misses your first commit or pulls an upstream commit into your interactive todo list. If your branch contains internal merge commits, `HEAD~N` walks only first-parent history and can miscount.
- **`git rebase -i main` couples two operations:** It simultaneously rewrites your commit history *and* advances your branch onto `M2`. If `M1` or `M2` conflicts with `F1`, you end up resolving merge conflicts while trying to squash or reorder commits.

## Computing and Using the Merge-Base

`git merge-base <upstream> HEAD` finds the best common ancestor between `<upstream>` and your current branch:

```bash
git merge-base origin/main HEAD
```

Passing that commit hash to `git rebase -i` opens the todo list containing *only* the commits unique to your branch:

```bash
git rebase -i "$(git merge-base origin/main HEAD)"
```

In modern Git (2.24+), `git rebase -i --keep-base origin/main` expresses the same intent without subshell substitution. See [update-refs and keep-base](10-update-refs-and-keep-base.md) for a detailed comparison.

### When `--fork-point` Matters

If `origin/main` itself was force-pushed or rebased (for example, a commit on `main` was amended), `git merge-base origin/main HEAD` may walk further back than the commit you originally branched from. Use `--fork-point` to inspect `origin/main`'s reflog and locate the exact historical commit where your branch diverged:

```bash
git rebase -i "$(git merge-base --fork-point origin/main HEAD)"
```

> [!NOTE]
> `git merge-base --fork-point` relies on local reflog entries for `origin/main`. In a fresh clone or CI runner without reflog history for `origin/main`, `--fork-point` returns no output and exits with status `1`, so fall back to standard `git merge-base` in automated scripts.

## Preserving Internal Merge Commits with `--rebase-merges`

If your feature branch pulled in a sub-branch with a merge commit (`git merge --no-ff subfeature`), a plain `git rebase -i` flattens the graph and drops the merge commit, replaying every commit linearly. That often reintroduces conflicts you already resolved during the merge.

Pass `--rebase-merges` (`-r`) alongside `--keep-base` to preserve the internal branch topology while rewriting from the merge-base:

```bash
git rebase -i -r --keep-base origin/main
```

The interactive todo list uses `label`, `reset`, and `merge` commands to reconstruct the internal merge structure without advancing onto `origin/main`.

## Runnable Example: Clean Up a Branch and Verify with `range-diff`

This script creates a diverged `main` and `feature` branch, squashes a fixup commit from the merge-base without pulling `main`'s changes, and verifies the rewrite using `git range-diff`.

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -b main
git config user.name "Dev"
git config user.email "dev@example.com"

echo "v1" > README.md
git add README.md
git commit -m "M0: initial"

git switch -c feature
echo "fn alpha() {}" > lib.txt
git add lib.txt
git commit -m "feat: add alpha"

echo "fn beta() {}" >> lib.txt
git commit -am "feat: add beta"

echo "fn alpha() { return 1; }" > lib.txt
echo "fn beta() {}" >> lib.txt
git commit -am "fixup! feat: add alpha"

# Save original tip for range-diff comparison
old_tip=$(git rev-parse HEAD)

# Advance main independently
git switch main
echo "upstream" >> README.md
git commit -am "M1: upstream docs"

# Rebase feature from merge-base using autosquash
git switch feature
base=$(git merge-base main HEAD)
echo "Merge-base is: $(git rev-parse --short "$base")"

GIT_SEQUENCE_EDITOR=true git rebase -i --autosquash "$base"

echo "=== Range-diff between old and rewritten branch ==="
git range-diff "$base..$old_tip" "$base..HEAD"
```

`git range-diff` confirms that the net code change is identical while `fixup! feat: add alpha` was folded cleanly into `feat: add alpha`, and `M1` remains unmerged on `main`.

## Failure Modes and Edge Cases

### Shallow Clones Missing the Merge-Base

In CI environments configured with `git clone --depth=1` (or shallow fetches), Git lacks the commit history needed to trace back to the common ancestor:

```text
fatal: Not a valid object name
```

Fetch deeper history (`git fetch --unshallow` or `git fetch --deepen=50`) before running `git merge-base`.

### Criss-Cross Merges (Multiple Merge-Bases)

If two branches merged each other back and forth, `git merge-base A B` returns a single arbitrary candidate, whereas `git merge-base --all A B` returns multiple commits (which breaks `"$(git merge-base --all ...)"` as a single argument to `git rebase -i`). In those topologies, prefer `git rebase -i --keep-base <upstream>`, which handles base selection internally.

### Detached HEAD

Running `git merge-base main HEAD` on a detached `HEAD` works normally for computing the ancestor, and `git rebase -i "$base"` rewrites the detached commits without moving any branch pointer. Check `git status` before rebasing if you expect a branch ref to move.

## Related Chapters

- [Interactive Rebase](02-interactive-rebase.md)
- [update-refs and keep-base](10-update-refs-and-keep-base.md)
- [git range-diff](../01-commits-and-history/12-git-range-diff.md)
