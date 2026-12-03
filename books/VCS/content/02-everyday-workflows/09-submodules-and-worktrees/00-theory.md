---
title: Theory
---
# Theory: Submodules Pin a Hash; Worktrees Share an Object Store

Git submodules and Git worktrees both create multiple working directories from Git repositories, which leads to frequent confusion. Under the hood, they operate at completely different layers of Git's storage and reference model:

- A **submodule** is a cross-repository pointer stored inside a tree object. The superproject records an exact commit hash from another repository, ensuring every clone checks out the exact same dependency state.
- A **worktree** is a multi-checkout mechanism for a single repository. Multiple working directories share one `.git/objects` store and ref namespace while maintaining independent `HEAD` and index files.

## Submodules: Gitlinks (`160000`) and Commit Pinning

In a standard Git repository, a tree object contains two kinds of entries: blobs (`100644` for regular files, `100755` for executables, `120000` for symlinks) and subtrees (`040000` for directories). A submodule introduces a third entry type: a **gitlink** with mode `160000` and object type `commit`.

```text
Superproject Tree (commit a1b2c3d)
├── 100644 blob   8f3a19...  README.md
├── 040000 tree   4d92e0...  src/
└── 160000 commit 9e01f4...  vendor/libfoo   <-- gitlink (pinned commit hash)
```

Because the gitlink stores only a commit hash—never a branch name or a tag name—the superproject's tree hash cryptographically pins the exact state of `vendor/libfoo`. Checking out `a1b2c3d` six months later reproduces the exact same tree of `vendor/libfoo`, even if `vendor/libfoo`'s `main` branch has moved forward by hundreds of commits.

### Three Places Submodule Metadata Lives

Git separates *where* to fetch a submodule from *which* commit to check out:

| Location | Tracked in Git? | Purpose |
| :--- | :--- | :--- |
| Tree entry (`160000` gitlink) | Yes (in tree/index) | Pins the exact commit hash for the submodule path |
| `.gitmodules` | Yes (regular blob) | Declares path, upstream URL, optional branch, and update strategy |
| `.git/config` | No (local only) | Stores active/initialized status and local URL overrides |
| `.git/modules/<name>/` | No (local only) | Holds the submodule's actual `.git` object store and refs |

Notice that `.gitmodules` is purely advisory configuration for Git porcelain commands (`git submodule init`, `sync`, `update`). The plumbing layer only cares about the `160000` gitlink in the tree.

> [!NOTE]
> Modern Git stores each submodule's repository database inside the superproject's `.git/modules/<name>/` directory and places a plain `.git` file inside the submodule's working tree containing `gitdir: ../../.git/modules/<name>`. This keeps the working directory free of nested `.git/` directories so the superproject can switch branches cleanly even when a submodule does not exist on the target branch.

### Detached HEAD by Design

When the superproject checks out a submodule via `git submodule update`, Git checks out the exact commit hash recorded by the gitlink. Because a hash is not a branch, the submodule enters **detached HEAD** state.

This behavior is intentional: a submodule checkout is a reproducible snapshot, not an active development branch. If you commit inside a submodule while in detached HEAD, that commit is reachable only from the submodule's `HEAD` (and reflog) until you either create a branch or stage and commit the new gitlink hash in the superproject.

## Worktrees: One Object Store, Many Checkouts

A standard repository has a 1:1 relationship between its `.git` directory and its working tree. `git worktree` breaks that 1:1 coupling by separating **shared repository state** from **per-worktree state**.

```text
my-repo/                         (main worktree)
├── .git/
│   ├── objects/                 <-- SHARED: all blobs, trees, commits, packs
│   ├── refs/                    <-- SHARED: branches, tags, remotes
│   ├── config                   <-- SHARED (unless worktreeConfig enabled)
│   ├── HEAD                     <-- main worktree HEAD
│   ├── index                    <-- main worktree staging area
│   └── worktrees/
│       └── hotfix/              <-- per-worktree admin dir
│           ├── HEAD             <-- hotfix HEAD
│           ├── index            <-- hotfix staging area
│           ├── gitdir           <-- points to ../my-repo-hotfix/.git
│           └── commondir        <-- points back to ../.. (.git/)
└── src/

my-repo-hotfix/                  (linked worktree)
├── .git                         <-- file: "gitdir: /path/to/my-repo/.git/worktrees/hotfix"
└── src/
```

When Git runs inside `my-repo-hotfix`, it reads the `.git` file, locates `.git/worktrees/hotfix`, and follows `commondir` to find `.git/objects` and `.git/refs`. Objects fetched or committed in any worktree are immediately visible to all other worktrees with zero extra disk duplication for history.

### Per-Worktree vs. Shared State

Understanding what is isolated and what is shared prevents subtle workflow collisions:

- **Isolated per worktree**: `HEAD`, `index` (staging area), `MERGE_HEAD`, `CHERRY_PICK_HEAD`, `REVERT_HEAD`, `BISECT_*`, `rebase-merge/`, `logs/HEAD`, and `index.lock`. You can run an interactive rebase in one worktree while running `git bisect` in another.
- **Shared across all worktrees**: `.git/objects/` (including packfiles and alternates), `.git/refs/` (branches, tags, remote-tracking refs), `.git/hooks/`, `.git/info/exclude`, and `.git/config` (unless `extensions.worktreeConfig` is enabled for per-worktree overrides).

### The Single-Checkout Branch Invariant

Git refuses to check out the same branch in two linked worktrees at the same time:

```text
fatal: 'main' is already used by worktree at '/home/dev/my-repo'
```

If two worktrees pointed `HEAD` at `refs/heads/main` simultaneously, committing in worktree A would advance `refs/heads/main` without updating worktree B's `index` or working directory. Worktree B would immediately appear to have inverse staged or unstaged changes relative to the new `HEAD`. Enforcing one checkout per branch guarantees that each branch's working tree and index stay coherent.

## Failure Modes and State Desync

Both mechanisms have distinct failure modes rooted in their architecture:

- **Submodule desync**: Updating a submodule working tree locally changes the working directory without updating the superproject's index, while pulling a superproject update changes the gitlink in the tree without automatically updating the submodule working directory (unless `submodule.recurse=true` is configured).
- **Orphaned submodule commits**: Committing inside a submodule's detached HEAD and then running `git submodule update` without `--merge` or `--rebase` resets `HEAD` back to the superproject's pinned hash, leaving the new commit reachable only in the submodule's reflog.
- **Broken worktree links**: Moving or deleting a linked worktree directory with OS tools (`mv` or `rm -rf`) instead of `git worktree move` or `git worktree remove` leaves stale pointers in `.git/worktrees/<name>/gitdir`, requiring `git worktree repair` or `git worktree prune`.

## Summary Comparison

| Property | Submodules | Worktrees |
| :--- | :--- | :--- |
| **Granularity** | Cross-repository composition | Intra-repository parallel checkouts |
| **Git Object Model** | `160000` gitlink entry in a tree | Shared `.git/objects`, separate `worktrees/` admin dir |
| **Version Pinning** | Exact commit hash pinned per superproject commit | Independent `HEAD` per directory on any branch or commit |
| **Disk Sharing** | Separate `.git/modules/<name>` per dependency | Single `.git/objects` store shared by all worktrees |
| **Typical Role** | Vendored dependencies, shared libraries, firmware/IP | Parallel feature work, code review, hotfixes, concurrent agents |
