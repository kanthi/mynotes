---
title: 'rebase --onto: cut a commit chain off one base and replay on another'
---

# rebase --onto: cut a commit chain off one base and replay on another

Standard `git rebase <upstream>` takes every commit reachable from your current branch that is not in `<upstream>`, and replays them onto `<upstream>`. When you need to cut a commit chain away from one base (`<upstream>`) and replay it onto a *different* target (`<newbase>`), use the three-argument form:

```bash
git rebase --onto <newbase> <upstream> [<branch>]
```

## How the Three Arguments Work

Read `git rebase --onto <newbase> <upstream> <branch>` as:

1. Compute the commit range `<upstream>..<branch>` (commits in `<branch>` that are *not* in `<upstream>`).
2. Replay only those commits onto `<newbase>`.
3. Move `<branch>` (or the current branch if `<branch>` is omitted) to the newly replayed tip.

```text
Before:
A---B---C  main (<newbase>)
     \
      D---E  feat-a (<upstream>)
           \
            F---G  feat-b (<branch>)

Command: git rebase --onto main feat-a feat-b

After:
A---B---C  main
         \
          F'---G'  feat-b
```

Commits `D` and `E` are excluded because they are reachable from `feat-a` (`<upstream>`). Only `F` and `G` are replayed onto `main` (`<newbase>`).

## Three Production Scenarios

### 1. Rescuing a Dependent Branch After Upstream Was Squash-Merged

You branched `feat-b` off `feat-a`. Then `feat-a` was squash-merged into `main` on GitHub/GitLab, creating a new commit `S` on `main` whose hash does not match `D` or `E`. If you run a plain `git rebase main` from `feat-b`, Git tries to replay `D` and `E` on top of `S`, causing massive conflicts.

Fix it by explicitly excluding `feat-a`:

```bash
git rebase --onto main feat-a feat-b
```

If `feat-a` was already deleted, pass the commit hash where `feat-b` originally branched off (find it with `git log --oneline` or `git reflog`):

```bash
git rebase --onto main <last-commit-of-feat-a> feat-b
```

### 2. Transplanting a Hotfix Branch onto a Release Branch

A `hotfix` branch was accidentally created from `develop` instead of `release/v2.1`. Replay only the `hotfix` commits onto `release/v2.1`:

```bash
git rebase --onto release/v2.1 develop hotfix
```

### 3. Excising a Block of Commits from the Middle of a Branch

Suppose your branch has `A---B---C---D---E`, and commits `B` and `C` were experimental work you want to remove while keeping `D` and `E`:

```bash
# Replay everything after C onto A
git rebase --onto <sha-A> <sha-C> HEAD
```

## Runnable Example: Untangling Stacked Branches

Run this script to simulate `feat-a` being squash-merged into `main` while `feat-b` depends on `feat-a`, then cleanly rebasing `feat-b` with `--onto`:

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -b main
git config user.name "Engineer"
git config user.email "engineer@example.com"

echo "base" > app.txt
git add app.txt && git commit -m "chore: base"

# feat-a adds api.txt
git switch -c feat-a
echo "api v1" > api.txt
git add api.txt && git commit -m "feat: add api v1"
echo "api v2" >> api.txt
git add api.txt && git commit -m "feat: refine api"

# feat-b branches off feat-a and adds ui.txt
git switch -c feat-b
echo "ui v1" > ui.txt
git add ui.txt && git commit -m "feat: add ui"
echo "ui v2" >> ui.txt
git add ui.txt && git commit -m "test: add ui tests"

# Simulate feat-a being squash-merged into main
git switch main
git merge --squash feat-a
git commit -m "feat: add api (#42)"

echo "=== Before rebase --onto (feat-b still sits on old feat-a) ==="
git log --oneline --graph --all

# Cut feat-a out and replay only feat-b's commits onto main
git rebase --onto main feat-a feat-b

echo "=== After rebase --onto ==="
git log --oneline --graph main feat-b
```

`feat-b` now sits cleanly on top of `main` with only `feat: add ui` and `test: add ui tests`, without replaying `feat-a`'s squashed commits.

## Failure Modes and Traps

- **Swapping `<newbase>` and `<upstream>`**: `git rebase --onto feat-a main feat-b` replays *everything* in `main..feat-b` (including `feat-a`) onto `feat-a`—the exact opposite of what you want. Always verify the order: `--onto <destination> <cut-point> <branch-to-move>`.
- **Using a force-pushed `<upstream>` branch name**: If someone already rebased or rewrote `feat-a`, the branch name `feat-a` points to *new* hashes that are no longer ancestors of `feat-b`. In that case, `feat-a..feat-b` includes the old `feat-a` commits too. Always pass the *old* commit SHA from `feat-b`'s history as `<upstream>`.
- **Detached `HEAD` confusion**: Omitting `<branch>` moves whichever branch is currently checked out. Passing `<branch>` checks out `<branch>` first and moves it, leaving you on `<branch>` when finished.

For automated stacked-branch rebasing without manual `--onto` invocations, see [Update Refs and Keep Base](10-update-refs-and-keep-base.md).
