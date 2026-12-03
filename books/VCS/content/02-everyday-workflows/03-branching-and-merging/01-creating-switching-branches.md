---
title: Creating and Switching Branches
---

# Branch to Create a Safe Working Area

Isolating work on a dedicated branch prevents half-finished changes, experimental refactors, and broken builds from polluting the integration branch (`main`). Since Git 2.23, `git switch` is the dedicated command for creating and switching branches, replacing the overloaded `git checkout` for branch operations while leaving file restoration to `git restore`.

## Creating and Switching with `git switch`

`git switch` separates branch navigation from path-level file restoration, eliminating the ambiguity where `git checkout foo` could mean either "switch to branch `foo`" or "discard my working-tree edits to file `foo`."

| Task | Modern command (`git switch`) | Legacy equivalent (`git checkout`) |
| :--- | :--- | :--- |
| Switch to existing branch | `git switch feature/api` | `git checkout feature/api` |
| Create and switch to new branch | `git switch -c feature/api` | `git checkout -b feature/api` |
| Create branch from a specific start point | `git switch -c hotfix/v2 v2.1.0` | `git checkout -b hotfix/v2 v2.1.0` |
| Force-reset existing branch to start point | `git switch -C feature/api main` | `git checkout -B feature/api main` |
| Return to previous branch | `git switch -` | `git checkout -` |
| Switch to detached `HEAD` | `git switch --detach v2.1.0` | `git checkout v2.1.0` |

> [!TIP]
> Use `git switch -c <branch> <start-point>` whenever starting a new task from `origin/main` after a `git fetch`, rather than branching from a potentially stale local `main`. For example: `git fetch origin && git switch -c feat/rate-limit origin/main`.

### Creating a Branch Without Switching

To bookmark the current commit or another revision without changing your working tree, use `git branch`:

```bash
git branch backup/pre-refactor
git branch release/2.4 origin/release/2.4
```

## Listing, Tracking, and Inspecting Branches

`git branch` with verbosity flags shows which upstream branch each local branch tracks and whether it is ahead, behind, or diverged:

```bash
git branch -vv
```

```text
* feat/rate-limit 8a31c9f [origin/feat/rate-limit: ahead 2] Add token bucket middleware
  main            4f10b22 [origin/main] Merge pull request #142
  stale-experiment 19c0a11 [origin/stale-experiment: gone] WIP: old parser
```

Key flags for day-to-day branch hygiene:

- `git branch -a`: Lists both local branches (`refs/heads/*`) and remote-tracking branches (`refs/remotes/*`).
- `git branch --merged main`: Lists branches whose tip is already reachable from `main` (safe to delete).
- `git branch --no-merged main`: Lists branches with unmerged commits.
- `git branch -u origin/main`: Sets or updates the upstream tracking branch for the current branch.

## Switching With Uncommitted Changes

When you run `git switch <target>`, Git compares the current `HEAD` tree, the target branch tree, and your working tree + index:

1. **No overlap**: Files you modified in the working tree were not changed between `HEAD` and `<target>`. Git switches branches and carries your uncommitted edits onto `<target>`.
2. **Identical change**: Your working tree matches `<target>` for a modified file. Git switches cleanly.
3. **Collision**: A file with uncommitted changes in your working tree differs between `HEAD` and `<target>`. Git aborts the switch to protect your work:

```text
error: Your local changes to the following files would be overwritten by checkout:
	src/config.go
Please commit your changes or stash them before you switch branches.
Aborting
```

### Handling Collisions Safely

You have three options when `git switch` aborts:

- **WIP commit on a new branch**: `git switch -c wip/save-state && git add -A && git commit -m "WIP: checkpoint before switching"` — safest when you want a permanent, reflog-backed snapshot.
- **Stash with untracked files**: `git stash push -u -m "config edits"` — useful for quick context switches; pop later with `git stash pop`.
- **Three-way merge on switch (`-m`)**: `git switch -m target-branch` attempts to merge your local changes into the target branch's version of those files, leaving conflict markers if they overlap.

> [!WARNING]
> Avoid `git switch -f` (`--discard-changes`) unless you explicitly intend to destroy uncommitted tracked modifications. Unlike committed changes, uncommitted working-tree edits have no reflog entry and cannot be recovered by Git once overwritten.

## Renaming and Deleting Branches

Rename the current branch or any local branch with `-m` (move):

```bash
git branch -m old-name new-name
```

Delete merged branches with `-d`, which refuses to delete a branch whose commits are not reachable from its upstream or `HEAD`:

```bash
git branch -d feat/rate-limit
```

Force-delete an abandoned or squash-merged branch with `-D`:

```bash
git branch -D experiment/dead-end
```

### Cleaning Up Stale Remote-Tracking Branches

When a pull request is merged and deleted on the remote, your local `origin/*` tracking refs remain until pruned. Configure automatic pruning globally:

```bash
git config --global fetch.prune true
```

To remove local branches whose upstream remote branch is marked `[gone]`:

```bash
git fetch --prune
git branch -vv | awk '/: gone]/{print $1}' | xargs -r git branch -d
```

Using `-d` instead of `-D` in that pipeline ensures Git still verifies reachability before deleting local branches.

## Parallel Work Without Switching: `git worktree`

Switching branches in a single working directory forces you to stash or commit work in progress and invalidates build caches (like `target/`, `node_modules/`, or Go build caches) when branches touch core files. `git worktree` attaches additional working directories to the same `.git` repository:

```bash
git worktree add ../repo-hotfix -b hotfix/tls origin/main
```

Each worktree has its own `HEAD`, index, and working tree, while sharing the object database and refs. Git prevents checking out the same branch in two worktrees simultaneously, avoiding split-brain ref updates. Remove a finished worktree with:

```bash
git worktree remove ../repo-hotfix
```

## Failure Modes

- **Accidental commits on `main`**: If you commit directly to `main` instead of a feature branch, create the feature branch at `HEAD` and reset `main` back to `origin/main` before pushing: `git branch feat/my-change && git reset --hard origin/main && git switch feat/my-change`.
- **Case-insensitive filesystem collisions**: On macOS (APFS case-insensitive) or Windows, creating `Feature/Auth` when `feature/auth` exists causes ref-resolution ambiguity on loose refs. Enforce lowercase kebab-case branch names via team convention or CI hooks.
- **Branching from a dirty, wrong base**: Always verify `git status` and `git log -n 1` before `git switch -c` so you do not inadvertently carry another feature's commits into a new branch.
