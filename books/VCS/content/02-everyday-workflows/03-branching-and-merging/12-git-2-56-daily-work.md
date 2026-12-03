---
title: Git 2.56 for Daily Work
---

# Git 2.56 for Daily Work: `add --resolved`, `branch --delete-merged`, and Friends

Git 2.56 introduces targeted ergonomics for two high-friction daily workflows: safely staging resolved merge conflicts (`git add --resolved`), and filtering or pruning local topic branches by their configured upstream (`git branch --forked` and `git branch --delete-merged`). Together, they replace fragile shell one-liners (`grep -rn '<<<<<<<'` and `git branch --merged | xargs git branch -d`) with built-in, guarded primitives.

## Safe Conflict Staging with `git add --resolved`

Running `git add -u` or `git add .` after resolving a large merge can accidentally stage files that still contain `<<<<<<<`, `=======`, or `>>>>>>>` markers. `git add --resolved` refuses to stage *any* matching unmerged path if any of them still contains conflict markers in the working tree.

```bash
# Stage all unmerged paths only if zero conflict markers remain across all of them
git add --resolved

# Or scope to a directory or pathspec
git add --resolved -- src/
```

See [git add --resolved for Conflict Markers](13-git-add-resolved.md) for the full semantics, including binary/deletion handling and atomicity guarantees.

## Pruning Merged Topic Branches with `git branch --delete-merged`

Historically, cleaning up local branches after upstream merges required piping `git branch --merged` through `grep -v` and `xargs git branch -d`—a pattern that broke on worktrees, deleted `main` if checked out elsewhere, or misidentified newly created local branches that had not been pushed yet.

`git branch --delete-merged <pattern>` deletes local branches whose configured upstream matches `<pattern>` **and** whose tip commit is reachable from that upstream:

```bash
# Preview which local branches forked from origin/main are fully merged into it
git branch --delete-merged --dry-run origin/main

# Delete those branches
git branch --delete-merged origin/main
```

`<pattern>` accepts:

- A specific ref (`origin/main`, `main`)
- A remote name (`origin`, which resolves to the branch `origin/HEAD` points at)
- A shell-style glob (`'origin/*'`), repeatable to widen the match

You can also pass optional `<branch-pattern>` arguments to restrict which local branches are candidates:

```bash
# Only delete topic-* branches whose upstream matches any origin/* ref
git branch --delete-merged 'origin/*' 'topic-*'
```

### Built-In Safety Guards

Git 2.56 refuses to delete a matching branch whenever any of these five conditions holds:

1. **Missing upstream**: Its configured upstream ref no longer exists.
2. **Checked out in a worktree**: The branch is currently checked out in the main repository or any linked `git worktree`.
3. **Unpushed / ambiguous local tip**: Pushing the branch to its configured `branch.<name>.remote` would update its upstream (preventing deletion of a branch that only looks merged right after a pull, as determined by push/fetch refspecs).
4. **Local upstream dependency**: Another local branch that is *not* being deleted uses this branch as its upstream.
5. **Explicit opt-out**: `branch.<name>.deleteMerged` is set to `false`:

```bash
# Protect a long-lived local branch from --delete-merged while keeping git branch -d working
git config branch.release-prep.deleteMerged false
```

> [!WARNING]
> `git branch --delete-merged` checks **commit reachability** (`merge-base --is-ancestor`). If your team uses **squash-and-merge** or **rebase-and-merge** on GitHub or GitLab, the local branch's original commit hashes are not ancestors of `origin/main`, so `--delete-merged` will leave those branches untouched.

## Filtering Branches by Upstream with `git branch --forked`

`git branch --forked <branch>` (which implies `--list`) lists only local branches whose configured upstream matches `<branch>`. Like `--delete-merged`, `<branch>` can be a ref, a remote name, or a shell glob, and the flag is repeatable:

```bash
# List all local branches tracking origin/main
git branch --forked origin/main

# List all local branches tracking any branch on origin or upstream
git branch --forked 'origin/*' --forked 'upstream/*'
```

Combining `--forked` with `--merged` or `--no-merged` gives an instant status view of active work:

```bash
# Show unmerged work forked from origin/main
git branch --forked origin/main --no-merged origin/main
```

## Runnable Demo: `--forked` and `--delete-merged`

Run this script to create an upstream bare remote, two local branches (one merged upstream, one still ahead), and exercise `--forked` and `--delete-merged --dry-run`:

```bash
#!/usr/bin/env bash
set -euo pipefail

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

git init --bare -b main -q "$TMP/remote.git"
git clone -q "$TMP/remote.git" "$TMP/work"
cd "$TMP/work"

git config user.email "dev@example.com"
git config user.name "Dev"

echo "v1" > app.txt
git add app.txt && git commit -qm "init"
git push -qu origin main

# Branch 1: forked from origin/main, pushed and merged into main
git switch -c feat-done --track origin/main -q
echo "done" > done.txt
git add done.txt && git commit -qm "feat: done"
git switch main -q
git merge --ff-only feat-done -q
git push -q origin main

# Branch 2: forked from origin/main, still has unmerged local commits
git switch -c feat-wip --track origin/main -q
echo "wip" > wip.txt
git add wip.txt && git commit -qm "feat: wip"
git switch main -q

echo "=== Branches forked from origin/main ==="
git branch --forked origin/main

echo "=== Dry-run delete-merged ==="
git branch --delete-merged --dry-run origin/main

echo "=== Executing delete-merged ==="
git branch --delete-merged origin/main
git branch --forked origin/main
```

Output:

```text
=== Branches forked from origin/main ===
  feat-done
  feat-wip
=== Dry-run delete-merged ===
Would delete branch feat-done (was <sha>).
=== Executing delete-merged ===
Deleted branch feat-done (was <sha>).
  feat-wip
```

## Failure Modes

- **Forgetting `--track` when creating local branches**: Both `--forked` and `--delete-merged` match on `branch.<name>.merge` / `branch.<name>.remote`. A local branch created without `--track` (or `branch.autoSetupMerge` disabled) has no configured upstream and is ignored by both commands.
- **Unquoted globs expanded by the shell**: Running `git branch --delete-merged origin/*` without quotes lets Bash or Zsh expand `origin/*` against local files if a directory named `origin/` exists. Always quote glob patterns (`'origin/*'`).
- **Squash-merge false expectations**: Expecting `--delete-merged` to prune squash-merged PR branches leads to stale local branches piling up; for squash-merged workflows, inspect `git branch -vv` for `[origin/<branch>: gone]` after `git fetch --prune`.
