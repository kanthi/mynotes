---
title: Why Rebase
---

# Why Rebase? Clean History vs Merge Commits

`git rebase` replays a sequence of commits from one base commit onto another, creating new commit objects with new parent pointers and new hashes. While `git merge` preserves the exact branching topology by joining two histories with a two-parent merge commit, `git rebase` rewrites your branch's commits so they sit linearly on top of the target branch.

## How Rebase Rewrites the Commit Graph

When a feature branch diverges from `main`, both branches accumulate independent commits:

```text
      D---E---F  feature
     /
A---B---C---G---H  main
```

Running `git rebase main` while on `feature` executes a deterministic sequence:

1. Git computes the commit range `main..feature` (commits `D`, `E`, `F`), excluding anything already reachable from `main`.
2. Git resets `feature` (and `HEAD`) to `H`, the tip of `main`.
3. Git applies each commit in `main..feature` one by one as a three-way merge against the moving tip, creating new commit objects `D'`, `E'`, and `F'`.

```text
A---B---C---G---H  main
                 \
                  D'---E'---F'  feature
```

Even if `D'` has the exact same file diff, author, and commit message as `D`, its SHA-1 (or SHA-256) hash changes because its parent commit hash (`H` instead of `B`) and committer timestamp are part of the commit object.

> [!NOTE]
> Modern Git (2.26+) uses the `ort` merge engine for rebasing by default. Unlike older patch-based `git apply` backends, `ort` performs full three-way merges with rename detection and does not silently skip commits unless their diff is already present upstream.

## Why Teams Prefer Linear History

### Faster Archaeology with `git log` and `git bisect`

In a busy repository with dozens of concurrent branches, merge commits create a braided graph where `git log` interleaves unrelated changes and `git bisect` must traverse side-branches that may contain unbuildable intermediate states.

A linear history produced by rebasing before integration gives every commit a single parent:

- `git log --oneline` reads chronologically in exact integration order without `--first-parent` workarounds.
- `git bisect` steps cleanly through atomic, tested commits in $O(\log n)$ steps.
- `git blame` points directly to the feature commit that introduced a line, rather than an opaque merge commit or a "fixup" commit.

### Cleaner Reverts in Production

Reverting a single linear commit is unambiguous:

```bash
git revert <commit-sha>
```

Reverting a merge commit requires specifying which parent represents the mainline (`-m 1`), and re-introducing that branch later requires reverting the revert commit first—a frequent source of silent code loss during incident response.

## Runnable Example: Diverged History vs Rebased History

Run the following script in a temporary directory to observe how `merge` and `rebase` produce different commit graphs from identical source edits:

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -b main
git config user.name "Engineer"
git config user.email "engineer@example.com"

echo "v1" > app.txt
git add app.txt && git commit -m "chore: initial commit"

git switch -c feature
echo "feat-a" > feature.txt
git add feature.txt && git commit -m "feat: add feature part A"
echo "feat-b" >> feature.txt
git add feature.txt && git commit -m "feat: add feature part B"

git switch main
echo "v2" > main.txt
git add main.txt && git commit -m "fix: update main config"

# Save a copy of the diverged feature branch to compare merge vs rebase
git branch feature-merge feature

git switch feature-merge
git merge --no-edit main
echo "=== Merge graph ==="
git log --oneline --graph --all --decorate

git switch feature
git rebase main
echo "=== Rebase graph ==="
git log --oneline --graph feature main
```

In the merge output, `feature-merge` has a two-parent merge commit tying `main` into `feature-merge`. In the rebase output, `feature` sits cleanly ahead of `main` with a single-line history, ready for a fast-forward merge into `main`.

## Failure Modes and the Golden Rule

> [!CAUTION]
> Never rebase commits that have already been pushed to a shared branch where other developers have based new work. Rewriting shared history forces teammates to reconcile divergent commit hashes, often reintroducing deleted commits or duplicating changes.

### What Happens When You Rebase Shared History

If Developer A and Developer B both pull `feature` at commit `D`, and Developer A rebases `feature` onto `main` (creating `D'`) and force-pushes:

1. Developer B still has `D` in their local history and builds commit `X` on top of `D`.
2. When Developer B pulls, Git sees `D` and `D'` as unrelated commits with identical patches, creating duplicate history or merge conflicts.

Keep rebasing strictly for:
- Local, unpushed commits.
- Personal feature branches or pull requests where you are the sole author (updating via `git push --force-with-lease --force-if-includes`).

### Recovering from a Bad Rebase

Because Git never immediately deletes the original commit objects (`D`, `E`, `F`), you can always undo a rebase immediately afterward:

```bash
# Undo the most recent completed rebase
git reset --hard ORIG_HEAD

# Or inspect the reflog to find the pre-rebase tip of your branch
git reflog show feature
git reset --hard feature@{1}
```

For deeper comparisons of branching topologies, see [The Debate: Rebase vs Merge](05-rebase-vs-merge.md), [Rebase Theory](00-theory.md), and [Merge Types](../03-branching-and-merging/02-merge-types.md).
