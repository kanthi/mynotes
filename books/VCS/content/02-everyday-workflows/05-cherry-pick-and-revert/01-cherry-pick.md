---
title: Cherry-Pick
---

# Cherry-Pick: Moving Commits Surgically

`git cherry-pick` copies one or more existing commits from another branch and applies them as new commits on `HEAD`. It is the standard mechanism for extracting a bugfix from a feature branch, backporting a patch to a release branch, or salvaging work from an abandoned branch without merging unrelated commits.

## Core Syntax and Commit Selection

Apply a single commit onto the current branch:

```bash
git cherry-pick a1b2c3d
```

Apply multiple specific commits in the order listed:

```bash
git cherry-pick a1b2c3d e4f5g6h
```

Apply a contiguous range of commits:

```bash
# Excludes start_commit, includes end_commit
git cherry-pick A..B

# Includes start_commit as well (note the caret ^)
git cherry-pick A^..B
```

## Production Flags

| Flag | Long Form | Purpose |
| :--- | :--- | :--- |
| `-x` | — | Appends `(cherry picked from commit <sha>)` to the commit message |
| `-e` | `--edit` | Opens your editor to modify the commit message before committing |
| `-n` | `--no-commit` | Stages the changes in the index and working tree without creating a commit |
| `-s` | `--signoff` | Appends a `Signed-off-by:` trailer |
| `-m <n>` | `--mainline <n>` | Specifies which parent (1-indexed) to diff against when picking a merge commit |

### Always Use `-x` for Backports

When backporting a fix from `main` to a release branch, pass `-x` so future maintainers can trace the origin commit even after hashes diverge:

```bash
git switch release/v2.4
git cherry-pick -x 9f8e7d6
```

Do **not** use `-x` when cherry-picking unpushed commits between private local branches—the referenced SHA will cease to exist once you delete or rebase the temporary branch.

### Combining Changes with `--no-commit` (`-n`)

Use `-n` when you want to inspect the diff, adjust it, or fold multiple picked commits into one commit on the target branch:

```bash
git cherry-pick -n a1b2c3d e4f5g6h
git diff --staged
git commit -m "fix: backport rate-limiter guard for v2.4"
```

### Cherry-Picking a Merge Commit (`-m 1`)

A merge commit has two or more parents, so Git cannot infer which parent represents the baseline:

```text
error: commit 4d5e6f7 is a merge but no -m option was given.
```

Pass `-m 1` to treat the first parent (the branch that was merged *into*, typically `main`) as the baseline and apply the entire net diff brought in by the merged branch:

```bash
git cherry-pick -m 1 4d5e6f7
```

## Conflict Resolution Lifecycle

When a cherry-pick hits a conflict, Git pauses and writes `.git/CHERRY_PICK_HEAD` pointing to the source commit.

1. Inspect conflicted files with `git status`.
2. Resolve the conflict markers (`<<<<<<<`, `=======`, `>>>>>>>`) in your editor.
3. Stage the resolved files: `git add <file>`.
4. Complete the commit: `git cherry-pick --continue`.

If you resolve a conflict and discover the change is already obsolete (empty diff), pass `--skip` instead of `--continue`, or configure `--empty=drop` (in Git 2.45+):

```bash
git cherry-pick --skip
```

### `--abort` vs `--quit`

- `git cherry-pick --abort` cancels the entire operation and resets `HEAD`, the index, and the working tree back to the state before `cherry-pick` started.
- `git cherry-pick --quit` clears the cherry-pick sequencer state (`CHERRY_PICK_HEAD`), leaving any already-picked commits on `HEAD` and keeping the current working tree intact.

> [!CAUTION]
> Never run `git commit` directly with your own message when resolving a multi-commit cherry-pick sequence unless you only want a single commit—use `git cherry-pick --continue` so Git preserves the original author metadata and continues through the remaining commits in the sequence.

## Runnable Example: Surgical Pick with Conflict Recovery

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -b main
git config user.name "Dev"
git config user.email "dev@example.com"

printf "timeout=30\nretries=3\n" > config.ini
git add config.ini
git commit -m "chore: initial config"

# Feature branch adds a new feature AND fixes a critical bug
git switch -c feat/overhaul
printf "timeout=30\nretries=3\nmode=async\n" > config.ini
git commit -am "feat: enable async mode"

printf "timeout=5\nretries=3\nmode=async\n" > config.ini
git commit -am "fix: lower default timeout to 5s"
fix_sha=$(git rev-parse HEAD)

# Backport ONLY the timeout fix onto main
git switch main
echo "=== Cherry-picking $fix_sha onto main ==="
if ! git cherry-pick -x "$fix_sha"; then
  echo "Conflict detected; resolving to keep main without async mode:"
  printf "timeout=5\nretries=3\n" > config.ini
  git add config.ini
  git cherry-pick --continue --no-edit
fi

echo "=== Resulting main log and config ==="
git log -1
cat config.ini
```

Because the fix commit's context (`mode=async`) touched adjacent lines, `cherry-pick` paused for conflict resolution. Resolving it kept `timeout=5` on `main` without leaking `mode=async`, and `-x` recorded the provenance hash.

## Failure Modes and Pitfalls

### Hidden Semantic Dependencies

A cherry-pick can apply cleanly with zero textual conflicts and still break the build. For example, if commit `B` calls a helper function introduced in commit `A`, cherry-picking only `B` compiles cleanly in dynamic languages or passes `git apply`, only to fail at runtime with `NameError` or `undefined symbol`. Always run the test suite after cherry-picking onto a target branch.

### Duplicate Commits Polluting History

Cherry-picking a commit onto `main` while leaving the original commit on `feature` creates two commits with identical diffs and different hashes. When `feature` is eventually merged into `main`, `git log` shows both commits (unless `feature` is rebased onto `main` first so `patch-id` deduplication drops the duplicate).

## Related Chapters

- [Theory: Cherry-Pick and Revert are Patches with New Hashes](00-theory.md)
- [Deploying Hotfixes Without Merging Features](02-hotfixes-and-backports.md)
- [Ranges and `-x`](05-ranges-and-x.md)
- [Empty Picks](06-empty-picks.md)
