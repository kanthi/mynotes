---
title: 'Worktree Lifecycle for Parallel Work: add, prune, repair'
---

# Worktree Lifecycle for Parallel Work: `add`, `prune`, `repair`

A standard Git clone has one working tree linked to one `.git` directory. Switching branches rewrites tracked files in place, invalidates incremental build caches, and forces you to stash or commit half-finished work when an urgent hotfix or code review arrives. Linked worktrees solve this by attaching additional working directories to the same `.git` object store and reference database. Each worktree gets its own `HEAD`, index (`staging area`), working files, and operation state (`MERGE_HEAD`, `REBASE_HEAD`, `BISECT_*`), while sharing commits, blobs, tags, and remote-tracking refs with zero extra network fetches.

## How Git Stores Linked Worktrees

When you create a linked worktree, Git does not copy `.git`. Instead, it creates an administrative directory inside the main repository's `.git/worktrees/<name>/` and places a plain text `.git` file (not a directory) at the root of the new worktree pointing back to it.

```text
repo/                          # Main worktree
├── .git/
│   ├── HEAD                   # Main worktree HEAD
│   ├── index                  # Main worktree index
│   ├── objects/               # Shared object database
│   ├── refs/                  # Shared branches, tags, remotes
│   └── worktrees/
│       └── hotfix-104/        # Administrative dir for linked worktree
│           ├── HEAD           # Linked worktree HEAD
│           ├── index          # Linked worktree index
│           ├── commondir      # Points back to main .git
│           └── gitdir         # Points to ../repo-hotfix/.git
└── src/

repo-hotfix/                   # Linked worktree
├── .git                       # File: "gitdir: /abs/path/to/repo/.git/worktrees/hotfix-104"
└── src/
```

Because `objects/` and `refs/` are shared, a commit created in `repo-hotfix` is immediately visible to `git log` in `repo`, and `git fetch` in any worktree updates `refs/remotes/origin/*` for all of them.

> [!IMPORTANT]
> Git enforces a strict branch-checkout lock across worktrees: no two worktrees can have the same branch checked out simultaneously. Allowing two indices to advance the same branch ref independently would cause one worktree's index to silently fall out of sync with the branch tip.

## Creating Worktrees with `git worktree add`

`git worktree add <path> [<commit-ish>]` creates a new directory at `<path>` and checks out a branch or detached commit.

```bash
# 1. Create a new branch from origin/main in a sibling directory
git fetch origin
git worktree add -b hotfix/auth-timeout ../repo-hotfix origin/main

# 2. Check out an existing branch that is NOT currently checked out anywhere
git worktree add ../repo-review feature/payment-v2

# 3. Inspect a tag or commit in detached HEAD (bypasses the one-branch-per-worktree rule)
git worktree add --detach ../repo-v2.4 v2.4.0

# 4. Create an orphan worktree (useful for gh-pages or isolated docs)
git worktree add --orphan -b docs-site ../repo-docs
```

### Checking Out an Already-Checked-Out Branch

If `main` is checked out in your primary worktree and you run `git worktree add ../tmp main`, Git refuses with `fatal: 'main' is already checked out`. Use `--detach` when you only need a clean build or test run of `main`:

```bash
git worktree add --detach ../repo-ci-check main
```

If you need to reset an existing branch to a new starting point and check it out in a new worktree in one step, use `-B`:

```bash
git worktree add -B experiment/cache ../repo-exp origin/main
```

### Inspecting Active Worktrees

Use `git worktree list` to see every attached worktree, its current commit, and its checked-out branch. Add `--porcelain` for scripts:

```bash
git worktree list
# /home/dev/repo           a1b2c3d [main]
# /home/dev/repo-hotfix    e4f5a6b [hotfix/auth-timeout]
# /home/dev/repo-ci-check  a1b2c3d (detached HEAD)

git worktree list --porcelain
```

## Per-Worktree Configuration

By default, `git config` writes to `.git/config`, which is shared across all worktrees. If you need different settings in one worktree (for example, a different `user.email`, `sparse-checkout` cone, or `core.hooksPath`), enable `extensions.worktreeConfig` once per repository:

```bash
git config extensions.worktreeConfig true

# Now set config scoped strictly to the current worktree (.git/worktrees/<name>/config.worktree)
git worktree list
cd ../repo-hotfix
git config --worktree user.email "oncall@example.com"
```

> [!WARNING]
> Only enable `extensions.worktreeConfig` if all Git tools, IDEs, and container images touching the repository run Git 2.20 or newer. Older clients refuse to open repositories with unknown format extensions.

## Moving, Removing, and Pruning

Never rename or delete a linked worktree with plain `mv` or `rm -rf` unless you understand how to clean up the administrative metadata in `.git/worktrees/`.

### Moving a Worktree Cleanly

`git worktree move` relocates the working directory and updates both the `.git` pointer file and `.git/worktrees/<name>/gitdir` atomically:

```bash
git worktree move ../repo-hotfix /tmp/urgent-hotfix
```

Git refuses to move a worktree that is locked or contains uninitialized submodules (in older Git versions).

### Removing a Finished Worktree

When a hotfix or review is merged, remove the worktree with `git worktree remove`:

```bash
# Clean removal (fails if there are untracked or modified files)
git worktree remove ../repo-hotfix

# Force removal even with dirty files (does NOT delete the branch itself)
git worktree remove --force ../repo-hotfix

# Delete the branch separately if merged
git branch -d hotfix/auth-timeout
```

### Pruning Stale Metadata with `git worktree prune`

If a linked worktree directory was deleted manually with `rm -rf`, resided on a temporary volume that vanished, or was created by an ephemeral CI runner or AI coding sandbox, `.git/worktrees/<name>/` remains behind. Until that metadata is pruned, Git still considers that branch "checked out" and blocks you from checking it out elsewhere.

```bash
# Preview what would be pruned without deleting anything
git worktree prune --dry-run --verbose

# Remove stale administrative entries immediately
git worktree prune --verbose
```

By default, `git gc` automatically prunes stale worktree entries older than `gc.worktreePruneExpire` (default `3.months.ago`). If you create and destroy worktrees frequently, pass `--expire now` or shorten the window:

```bash
git config gc.worktreePruneExpire "7.days.ago"
```

> [!CAUTION]
> Before running `git worktree prune`, check `git worktree list` for `prunable` vs `locked` entries. If a worktree lives on a disconnected USB drive or unmounted network share, lock it with `git worktree lock --reason "external SSD" <path>` so `git gc` never prunes its metadata while unmounted.

## Repairing Broken Links with `git worktree repair`

If someone moved the main repository directory, moved a linked worktree directory with `mv` instead of `git worktree move`, or mounted the repository inside a container at a different absolute path (e.g., `/home/dev/repo` on the host vs `/workspace/repo` in Docker), the two-way link between `.git` and `.git/worktrees/<name>/gitdir` breaks.

Run `git worktree repair` to re-synchronize both sides:

```bash
# Run from the main repository, passing paths to any moved linked worktrees
cd /new/location/repo
git worktree repair /new/location/repo-hotfix /new/location/repo-review

# Or run from inside a moved linked worktree if the main repo hasn't moved
cd /new/location/repo-hotfix
git worktree repair
```

### Relative Paths for Containerized Workflows

Historically, `.git` files inside worktrees stored absolute paths, which broke whenever a repo was bind-mounted into a container at a different path. Git 2.48+ introduced `worktree.useRelativePaths`:

```bash
git config worktree.useRelativePaths true
git worktree repair
```

With relative paths enabled, sibling worktrees (`../repo-hotfix`) remain valid across host and container mounts as long as their relative directory layout stays intact.

## Failure Modes and Recovery

| Symptom | Root Cause | Fix |
| --- | --- | --- |
| `fatal: '<branch>' is already checked out at '<path>'` | Branch is active in another worktree, or that worktree was deleted via `rm -rf` | Run `git worktree list`; if the path is gone, run `git worktree prune` |
| `fatal: not a git repository: .../.git/worktrees/<name>` | Main repo or worktree was moved with `mv`, or container mount path changed | Run `git worktree repair <worktree-paths>` from the main repo |
| `git worktree remove` refuses with `contains modified or untracked files` | Dirty working tree or untracked build artifacts | Commit/stash changes or run `git worktree remove --force <path>` |
| Submodule state breaks across worktrees | Each worktree has its own submodule checkout, but older Git versions block `move`/`remove` | Run `git submodule update --init --recursive` inside the new worktree; use `git worktree remove --force` when tearing down |
| `git worktree prune` deleted metadata for an unmounted drive | Drive was unmounted past `gc.worktreePruneExpire` without a lock | Always run `git worktree lock <path>` for removable/networked worktrees |

## Related Chapters

- [Worktrees](02-worktrees.md) covers initial worktree concepts and daily usage.
- [Worktree Locks](07-worktree-locks.md) details `git worktree lock` and `unlock` for removable media.
- [Submodules](01-submodules.md) explains how nested repositories behave independently of worktrees.
