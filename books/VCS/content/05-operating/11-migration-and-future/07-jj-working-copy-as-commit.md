---
title: 'jj (Jujutsu): Working Copy as a Commit'
---

# jj (Jujutsu): Working Copy as a Commit

Jujutsu (`jj`) is a Git-compatible version control system that eliminates Git's staging index (`git add`) and detached-`HEAD` edge cases by treating the working copy itself as an ordinary, mutable commit. Every time you run a `jj` command, your working directory is automatically snapshotted into the current working-copy commit (`@`). History rewriting, stacked changes, and conflict resolution become uniform operations on commits rather than special-cased modes like `git rebase --continue` or `git stash`.

## Core Architecture: Working Copy as `@`

In Git, work moves through three states: working directory -> staging index -> committed snapshot. In `jj`, there are only commits in a DAG:

- **`@` (Working-Copy Commit)**: The commit currently checked out in your workspace. Editing a file on disk updates `@` on the next `jj` invocation—no `git add` or `git commit --amend` required.
- **`@-` (Parent Commit)**: The parent of `@`. When you finish a unit of work in `@`, running `jj new` creates a fresh empty commit on top of it, making the previous `@` your new `@-`.
- **No `git stash` needed**: Because uncommitted work is already a commit (`@`), switching to another task is just `jj new main` (leaving your previous `@` safely recorded in the DAG).

## Change IDs vs. Commit IDs

Rebasing or amending a commit in Git changes its SHA-1/SHA-256 hash, making it hard to track the same logical change across iterations. `jj` separates identity from content:

| Identifier | Stability | Purpose |
| :--- | :--- | :--- |
| **Change ID** (e.g., `kntqzsqt`) | Persistent across amends and rebases | Tracks the logical unit of change over its lifetime |
| **Commit ID** (e.g., `a4f91c2e`) | Content-addressed Git SHA | Identifies the exact immutable snapshot at one point in time |

When you amend a commit or rebase a stack, the Commit ID updates to reflect the new Git tree, while the Change ID stays constant—allowing `jj` (and reviewers) to follow the change across rewrites.

## Hands-On: Stacked Workflow and `jj absorb`

The following runnable session initializes a `jj` repository, builds a two-commit stack, automatically routes a bugfix into the right ancestor commit with `jj absorb`, and inspects the operation log:

```bash
#!/usr/bin/env bash
set -euo pipefail

mkdir jj-demo && cd jj-demo
jj git init

# 1. Create the first commit in the stack
jj describe -m "feat: add config loader"
cat <<'EOF' > config.py
def load_timeout():
    return 30
EOF

# 2. Create a second commit stacked on top of the first
jj new -m "feat: add http client using config"
cat <<'EOF' > client.py
from config import load_timeout

def fetch():
    return f"timeout={load_timeout()}"
EOF

# 3. Realize config.py needs a change (60 instead of 30) while working on top
jj new -m "fixup"
sed -i 's/30/60/' config.py

# jj absorb automatically moves hunks from @ into the ancestor commit
# that last modified those lines (the config loader commit)!
jj absorb

# 4. Inspect the resulting clean 2-commit stack
jj log
```

Notice what `jj absorb` did: instead of manually running `git commit --fixup` and `git rebase -i --autosquash`, `jj` analyzed line ownership in `@`, moved the `30 -> 60` edit directly into `"feat: add config loader"`, and automatically rebased `"feat: add http client using config"` on top of it.

## First-Class Conflicts and Non-Blocking Rebases

In Git, a merge conflict during `git rebase` halts execution halfway through a stack and puts the repository into a special `REBASING` state. `jj` stores conflict states directly inside the commit's tree object:

1. If you run `jj rebase -s <stack-root> -d main` and two commits conflict, `jj` finishes rebasing the entire stack immediately and marks the affected commits as `(conflict)` in `jj log`.
2. You can inspect or continue working on unrelated commits without resolving the conflict right away.
3. When ready, check out the conflicted commit (`jj edit <change-id>`), resolve the markers in your editor (or run `jj resolve`), and `jj` automatically snapshots the resolution and rebases all descendant commits.

```bash
# Check out a conflicted commit and launch your configured merge tool
jj edit kntqzsqt
jj resolve

# Or edit the conflict markers directly in the file; jj snapshots on the next command
jj status
```

## The Operation Log (`jj op log`)

Every `jj` command records an atomic transaction in `.jj/repo/op_store/`. Unlike `git reflog` (which tracks individual branch pointers and misses working-copy/index state), `jj op log` captures the entire repository state:

```bash
# View recent repository operations
jj op log --limit 5

# Undo the most recent operation (even a complex multi-branch rebase)
jj undo

# Restore the repository to any exact historical operation ID
jj op restore <operation-id>
```

> [!TIP]
> Because `jj undo` is itself recorded in the operation log, running `jj undo` twice toggles back and forth in older versions or undoes the undo—use `jj op log` and `jj op restore <op-id>` when jumping back multiple steps so you land on the exact snapshot you want.

## Failure Modes

- **Pushing stale bookmarks**: Unlike Git branches, `jj` bookmarks do not automatically move forward when you run `jj new` or edit `@`. Running `jj git push` before updating the bookmark pushes the old commit. Always advance the bookmark first (`jj bookmark set feat/auth -r @-`) and verify with `jj log` before pushing.
- **Snapshotting untracked build artifacts**: Because `jj` snapshots all non-ignored files in the working directory on every command, forgetting to add `target/`, `node_modules/`, or `.venv/` to `.gitignore` before running `jj status` or `jj log` can snapshot gigabytes of build artifacts into `@`. Add `.gitignore` rules *before* running build tools, or run `jj file untrack <path>` after updating `.gitignore`.
- **Attempting to push conflicted commits**: `jj git push` refuses to push any bookmark whose commit (or ancestor) contains an unresolved conflict, printing `Won't push commit ... since it has conflicts`. Resolve all `(conflict)` markers in the stack first.
- **Mixing `git` write commands in colocated repos**: Running `git add` or `git reset` in a colocated `.jj` + `.git` directory fights `jj`'s automatic working-copy snapshotting. Use `jj` commands exclusively for commits, rebases, and checkouts inside a `jj`-managed workspace.
