---
title: Worktrees
---
# Git Worktrees: The Modern Alternative

Switching branches in a single working directory forces you to stash half-finished edits, wait for language servers to re-index, and rebuild compiled artifacts from scratch. `git worktree` eliminates that friction by letting you check out multiple branches simultaneously in separate directories backed by one shared `.git/objects` store.

## Core Worktree Lifecycle

### Creating a Linked Worktree

Run `git worktree add` from any existing worktree to create a new directory with its own `HEAD` and `index`:

```bash
# Create a worktree for an existing branch
git worktree add ../repo-release release/v2.4

# Create a new branch and check it out in a new worktree
git worktree add -b feat/oauth ../repo-oauth main

# Create a detached-HEAD worktree at a tag or commit (useful for benchmarks/bisect)
git worktree add --detach ../repo-v2.3 v2.3.0
```

If you omit the branch name (`git worktree add ../repo-scratch`), Git creates a new branch named after the final path component (`repo-scratch`) starting at `HEAD`.

### Listing and Inspecting Worktrees

View all active worktrees, their `HEAD` commits, and checked-out branches:

```bash
git worktree list
```

```text
/home/dev/repo           a1b2c3d [main]
/home/dev/repo-oauth     e4f5a6b [feat/oauth]
/home/dev/repo-v2.3      9c8d7e6 (detached HEAD)
```

For scripts, CI runners, or editor integrations, use `--porcelain` (or `--porcelain -z` for NUL-delimited paths) to get machine-readable key-value stanzas:

```bash
git worktree list --porcelain
```

### Moving and Removing Worktrees

Always move or delete worktrees through `git worktree` subcommands so Git keeps the two-way links in `.git/worktrees/` synchronized:

```bash
# Move a worktree to a new path
git worktree move ../repo-oauth ../work/repo-oauth

# Remove a clean, unlocked worktree
git worktree remove ../work/repo-oauth

# Force removal when uncommitted changes exist (cannot remove locked worktrees without -f -f)
git worktree remove --force ../work/repo-oauth
```

`git worktree remove` deletes the working directory and its `.git/worktrees/<name>` administrative folder, while leaving the branch ref itself intact in `.git/refs/heads/`.

## The Bare-Repository + Worktree Layout

In a traditional clone, the primary directory holds `.git/` and is permanently tied to one checkout, while linked worktrees sit as siblings. Many engineering teams and AI-assisted parallel workflows prefer a **bare hub** layout where every branch lives in an equal sibling directory:

```text
project/
├── .bare/          # bare Git repository (objects, refs, worktrees/)
├── .git            # file containing: gitdir: ./.bare
├── main/           # worktree for main
├── feat-auth/      # worktree for feat/auth
└── hotfix-tls/     # worktree for hotfix/tls
```

Set up this layout from scratch:

```bash
mkdir project && cd project
git clone --bare git@github.com:org/project.git .bare
echo "gitdir: ./.bare" > .git

# Bare clones omit the default fetch refspec; restore it so remote-tracking branches work
git config remote.origin.fetch "+refs/heads/*:refs/remotes/origin/*"
git fetch origin

# Create worktrees inside project/
git worktree add main main
git worktree add -b feat/auth feat-auth origin/main
```

> [!TIP]
> Without configuring `remote.origin.fetch`, a bare clone does not populate `refs/remotes/origin/*` on `git fetch`, which breaks `git branch -vv`, `origin/main` references, and pull/rebase workflows inside linked worktrees.

## Per-Worktree Configuration and Sparse Checkout

By default, `git config` writes to `.git/config`, which applies to **all** worktrees. If you need different settings in one worktree—such as a custom `user.email`, a different build flag, or an isolated sparse-checkout cone—enable `extensions.worktreeConfig`:

```bash
git config extensions.worktreeConfig true
```

Once enabled, `--worktree` writes to `.git/worktrees/<name>/config.worktree` instead of the shared `.git/config`:

```bash
cd ../repo-oauth
git config --worktree user.email "dev+oauth@example.com"
```

Similarly, `git sparse-checkout` operates per worktree when `extensions.worktreeConfig` is active, letting you check out only `services/auth/` in one worktree while keeping the full monorepo checked out in another:

```bash
git -C ../repo-oauth sparse-checkout init --cone
git -C ../repo-oauth sparse-checkout set services/auth libs/crypto
```

> [!WARNING]
> Enabling `extensions.worktreeConfig` upgrades the repository format version to `1` (`core.repositoryformatversion = 1`). Any tool or older Git client (pre-2.20) accessing that `.git` directory must support `worktreeConfig`, or it will refuse to open the repository.

## Worktrees with Submodules

Git supports worktrees in repositories that contain submodules, but submodule working trees are **not** shared across worktrees. Each linked worktree checks out its own independent submodule working directory (and creates its own submodule store under `.git/worktrees/<name>/modules/`).

After creating a worktree in a repository with submodules, initialize the submodules inside that new worktree:

```bash
git worktree add ../repo-feature feat/new-ui
git -C ../repo-feature submodule update --init --recursive
```

## Common Failure Modes

- **Checking out an already-checked-out branch**: Git blocks `git worktree add ../other main` if `main` is active in another worktree. Use `--detach` if you only need to read or build `main` (`git worktree add --detach ../other main`), or create a new branch (`git worktree add -b temp-review ../other main`).
- **Shared build caches and ports**: Git isolates source files, not runtime environments. Running two dev servers or Docker Compose stacks from two worktrees simultaneously can collide on ports, `.env` files, or shared global caches unless each worktree uses isolated ports or container project names.
- **Ignored build artifacts are not copied**: Untracked and `.gitignore`d files (`node_modules/`, `target/`, `.venv/`, `.env`) do not exist in a fresh worktree. Either share a read-only dependency store (`pnpm`, `uv`, `sccache`) or bootstrap dependencies per worktree.
- **Deleting with `rm -rf`**: Removing a worktree directory with `rm -rf` leaves stale metadata in `.git/worktrees/` and keeps the branch locked against checkout until you run `git worktree prune`.
