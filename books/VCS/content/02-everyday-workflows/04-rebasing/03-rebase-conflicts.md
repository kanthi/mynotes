---
title: Rebase Conflicts
---

# Rebase Conflicts: How They Differ from Merge Conflicts

A merge conflict happens once, between the common ancestor (`merge-base`) and the two branch tips. A rebase conflict can happen *multiple times* during a single operation because `git rebase` replays each commit in your branch one by one onto the moving target base.

## Why Rebase Conflicts Repeat

Suppose `main` edited `config.yaml` and your `feature` branch has three commits (`C1`, `C2`, `C3`) that each touch `config.yaml`:

- When `git rebase main` replays `C1` onto `main`, it conflicts. You resolve it and run `git rebase --continue`.
- Git now replays `C2` onto `main + C1'`. If `C2` modifies lines adjacent to or overlapping the lines you just resolved in `C1'`, Git conflicts again.
- The same can happen for `C3`.

With `git merge`, Git only compares the final state of `feature` (`C3`) against `main`, so you resolve `config.yaml` once.

## The `--ours` and `--theirs` Inversion

The single most common mistake during a rebase conflict is reversing `--ours` and `--theirs`:

| Operation | `--ours` (Stage 2 / `HEAD`) | `--theirs` (Stage 3 / incoming) |
| :--- | :--- | :--- |
| `git merge feature` (on `main`) | `main` (your current branch) | `feature` (the branch being merged) |
| `git rebase main` (on `feature`) | `main` + already-replayed commits (`HEAD`) | The single commit from `feature` currently being replayed |

During `git rebase main`, Git first checks out `main` (detaching `HEAD`) and then replays your `feature` commits onto it. Therefore, **`HEAD` (`--ours`) is `main`**, and **`--theirs` is your `feature` commit**.

> [!WARNING]
> Running `git checkout --ours <file>` during a rebase discards your feature commit's changes to `<file>` and keeps upstream `main`. If you want your feature commit's version during a rebase, use `git restore --theirs <file>` (or `git checkout --theirs <file>`).

## Improving Visibility with `zdiff3` and `rerere`

### Enable `zdiff3` Conflict Markers

Standard conflict markers show only the two conflicting versions (`HEAD` and the incoming commit). Enabling `zdiff3` (Git 2.35+) adds the common ancestor (`|||||||`) between them, making it obvious what each side actually changed:

```bash
git config --global merge.conflictStyle zdiff3
```

### Enable `rerere` for Repeated Conflicts

`rerere` ("reuse recorded resolution") caches how you resolved a conflict hunk and automatically reapplies that resolution if the identical conflict appears again—either in a later commit of the same rebase or when re-running a rebase after aborting:

```bash
git config --global rerere.enabled true
```

## Runnable Example: Resolving a Multi-Commit Rebase Conflict

This script sets up a conflict between `main` and a two-commit `feature` branch, inspects the inverted markers, resolves the conflict, and completes the rebase:

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -b main
git config user.name "Engineer"
git config user.email "engineer@example.com"
git config merge.conflictStyle zdiff3

printf "port: 8080\ntimeout: 30s\n" > config.yaml
git add config.yaml && git commit -m "chore: base config"

git switch -c feature
printf "port: 9090\ntimeout: 30s\n" > config.yaml
git add config.yaml && git commit -m "feat: use port 9090"

printf "port: 9090\ntimeout: 30s\nretries: 3\n" > config.yaml
git add config.yaml && git commit -m "feat: add retries"

git switch main
printf "port: 8443\ntimeout: 30s\n" > config.yaml
git add config.yaml && git commit -m "chore: use TLS port 8443"

git switch feature
# Rebase will pause on the first commit due to port conflict
if ! git rebase main; then
  echo "=== Conflict markers (note HEAD is main=8443, incoming is feature=9090) ==="
  cat config.yaml
  # Resolve by keeping 8443 from main
  printf "port: 8443\ntimeout: 30s\n" > config.yaml
  git add config.yaml
  git rebase --continue
fi

echo "=== Final rebased history and file ==="
git log --oneline main..HEAD
cat config.yaml
```

Notice that once the first commit (`feat: use port 9090`) is resolved to `8443` and continued, the second commit (`feat: add retries`) applies cleanly without conflicting because it only appends `retries: 3`.

## Controlling a Paused Rebase

When a rebase stops on a conflict, you have four actions:

- **Resolve and continue**: Edit the conflicted files, run `git add <file>` to mark them resolved, then run `git rebase --continue`.
- **Skip the current commit**: Run `git rebase --skip` if the commit's changes are completely redundant with upstream `main`.
- **Abort completely**: Run `git rebase --abort` to restore the branch and working tree to their exact pre-rebase state.
- **Quit without restoring**: Run `git rebase --quit` to leave `HEAD` where it is and clean up rebase state (rarely needed; prefer `--abort`).

## Failure Modes and Traps

- **Using `--skip` when a commit is only partially redundant**: `--skip` drops the entire commit currently being replayed. Only use it when `git diff` confirms every change in that commit is already on `main`.
- **Resolving the same file across 10+ commits**: If a long-lived feature branch has 15 small commits touching the same lines, rebasing replays all 15 conflicts. Squash the feature branch into 1–2 logical commits *before* rebasing onto `main`, or use `git merge main` instead.
- **Leaving conflict markers in committed files**: Running `git add .` without verifying that all `<<<<<<<`, `|||||||`, and `>>>>>>>` markers are removed commits broken syntax into history. Check `git diff --check` before `git rebase --continue`.

For merge-side conflict mechanics and `rerere` details, see [Merge Conflicts](../03-branching-and-merging/04-merge-conflicts.md) and [Reusing Conflict Resolutions with rerere](../03-branching-and-merging/11-rerere.md).
