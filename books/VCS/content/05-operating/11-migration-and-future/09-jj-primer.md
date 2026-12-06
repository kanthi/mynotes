---
title: 'Jujutsu (jj) Primer: Revsets, DAG Operations, Bookmarks, and Stacked PRs'
---

# Jujutsu (jj) Primer: Revsets, DAG Operations, Bookmarks, and Stacked PRs

Jujutsu (`jj`) is a Git-compatible version control system that separates **change identity** from **commit identity**, treats the working copy as a live commit, and records every repository mutation in an append-only operation log. In 2025–2026 production workflows, `jj` runs directly on top of a standard `.git` object store (`--colocate`), allowing engineers to use `jj` locally for stacked changes, conflict-tolerant rebasing, and instant undo while collaborating with teams and CI systems that expect standard Git branches and pull requests.

## Core Architecture: Changes, Commits, and the Working Copy

In Git, a commit SHA-1/SHA-256 hash identifies both the snapshot and its position in history; amending or rebasing produces a new commit hash and severs any direct link to the previous version. Jujutsu introduces two distinct identifiers:

- **Change ID** (e.g., `kntqzsqt`): A stable, randomly generated identifier assigned when a change is created. Amending, splitting, or rebasing a change produces a new underlying Git commit hash, but the Change ID remains constant.
- **Commit ID** (e.g., `4f8a1c2d`): The immutable Git commit hash of a specific snapshot revision.

Jujutsu eliminates the staging area (index). Instead, the working directory is automatically snapshotted into the current working-copy commit—always denoted by `@`—on every `jj` command.

```bash
# Initialize a colocated jj repository inside an existing Git repo
jj git init --colocate

# Inspect the current DAG and working-copy commit (@)
jj status
jj log
```

```text
@  kntqzsqt user@example.com 2026-11-18 09:12:04 4f8a1c2d
│  (empty) (no description set)
◆  qpvuntsm user@example.com 2026-11-18 09:10:00 main 8a3b9e10
│  feat: add healthcheck endpoint
~
```

> [!NOTE]
> In `jj log`, `@` marks the working-copy commit, `◆` marks immutable commits (such as `main` or fetched remote branches), and `○` marks mutable local commits. Unique prefixes of Change IDs are highlighted so you only need to type 2–4 characters (such as `knt`) in commands.

### The Operation Log and Total Undo

Every `jj` command that modifies the repository—commits, rebases, squashes, bookmark moves, or fetches—appends an entry to the **operation log**. Nothing is destructively overwritten.

```bash
# View recent repository operations
jj op log --limit 5

# Undo the immediately preceding operation (even a bad rebase or abandon)
jj undo

# Restore the repository state to a specific operation ID
jj op restore 9c4e12ab
```

## Revsets: Querying the Commit Graph

`jj` replaces ad-hoc Git revision syntax (`HEAD~3..origin/main`) with **revsets**, a composable functional query language over the Directed Acyclic Graph (DAG). Revsets are used with `-r` across `jj log`, `jj rebase`, `jj abandon`, and configuration rules.

### Essential Revset Symbols and Operators

| Expression | Meaning | Git Equivalent (Approximate) |
| :--- | :--- | :--- |
| `@` | Current working-copy commit | `HEAD` (plus uncommitted working tree) |
| `@-` | Parent(s) of `@` | `HEAD^` |
| `@--` | Grandparent(s) of `@` | `HEAD~2` |
| `root()` | Virtual empty root commit of the repo | *(none)* |
| `trunk()` | Mainline branch head (`main`/`master` on `origin`) | `origin/main` |
| `x..y` | Ancestors of `y` that are not ancestors of `x` | `x..y` |
| `x::y` | Commits that are both descendants of `x` and ancestors of `y` | *(range DAG slice)* |
| `x::` | `x` and all of its descendants | *(none)* |
| `::x` | `x` and all of its ancestors | `x` |
| `x \| y` | Union of revsets `x` and `y` | `x y` |
| `x & y` | Intersection of revsets `x` and `y` | *(none)* |
| `x ~ y` | Set difference (`x` excluding `y`) | `x ^y` |

### Practical Revset Queries

```bash
# Show all mutable commits you authored that are not yet on trunk()
jj log -r 'trunk()..@ & mine()'

# Find all commits in the repository that currently contain unresolved conflicts
jj log -r 'conflicts()'

# Show all local branch heads (bookmarks) and their ancestors back to trunk
jj log -r 'trunk()..bookmarks()'
```

You can also define custom revset aliases in `~/.config/jj/config.toml` or `.jj/repo/config.toml`:

```toml
[revset-aliases]
'stack()' = 'ancestors(@) & mutable()'
'wip()' = 'description(exact:"") & mutable()'
```

## DAG Operations: Editing History Without Friction

Because `@` is already a commit and descendants automatically rebase whenever an ancestor changes, `jj` turns multi-step Git `rebase -i` sessions into single-command DAG operations.

### Creating, Describing, and Finishing Changes

```bash
# Set the commit message for the current working-copy commit @
jj describe -m "feat(auth): validate JWT audience claim"

# Create a new empty working-copy commit on top of @ (leaving the previous one behind)
jj new

# Shorthand: set message on @ and immediately create a new empty @ on top
jj commit -m "feat(auth): validate JWT audience claim"
```

### Amending, Squashing, and Splitting

```bash
# Move all changes from @ into its parent (@-)
jj squash

# Interactively select hunks from @ to squash into @-
jj squash -i

# Move changes from @ directly into a specific ancestor change ID
jj squash --into qpv

# Split @ into two sequential commits interactively
jj split

# Switch @ to edit an existing ancestor commit directly;
# all descendants automatically rebase when files change
jj edit knt
```

### Automatic Hunk Routing with `jj absorb`

When reviewing a stack of commits, fixup edits in `@` often belong to different earlier commits in the stack. `jj absorb` inspects each modified hunk in `@`, determines which mutable ancestor commit last touched those lines, and moves the hunk directly into that ancestor.

```bash
# Make fixes across multiple files in @, then absorb them into the right ancestors
jj absorb
```

Any hunks that touch lines modified by multiple ancestors or ambiguous contexts remain in `@` for manual `jj squash --into`.

### Rebasing Subtrees and Single Commits

`jj rebase` distinguishes three source modes:

- `-s <rev>` (source): Rebases `<rev>` **and all of its descendants** onto `-d <dest>`.
- `-b <rev>` (branch): Rebases the entire branch containing `<rev>` (from its fork point with `-d`) onto `-d <dest>`.
- `-r <rev>` (revision): Extracts **only** `<rev>` and moves it onto `-d <dest>`, re-parenting `<rev>`'s children onto `<rev>`'s old parent.

```bash
# Fetch latest remote state and rebase your current stack onto trunk()
jj git fetch
jj rebase -b @ -d 'trunk()'

# Move a single commit out of the middle of a stack onto main
jj rebase -r xvy -d main

# Remove a commit cleanly, re-parenting its children
jj abandon xvy
```

## First-Class Conflicts

In Git, a rebase stops at the first conflicted commit, leaving the repository in a half-rebased state until you resolve or abort. In `jj`, **conflicts are stored inside commit tree objects**. A rebase or merge always completes immediately, marking affected commits as conflicted (`×` in `jj log`), and even commits stacked on top of a conflicted commit remain valid DAG nodes.

To resolve a conflict:

```bash
# 1. Check out the conflicted commit (or create a child commit on top of it)
jj new xvy

# 2. Launch the configured 3-way merge tool (or edit conflict markers in place)
jj resolve

# 3. Squash the resolution back into the conflicted commit
jj squash
```

Because `jj` automatically propagates changes to descendants, resolving a conflict in an ancestor commit automatically resolves the corresponding conflict markers in all descendant commits that inherited it.

## Bookmarks and Stacked PR Workflows

Jujutsu uses **bookmarks** (known as branches in earlier versions) as named pointers to Change IDs. Unlike Git branches, `jj` does not have an "active checked-out branch" that advances automatically on every commit. You work in an anonymous DAG and move bookmarks explicitly when ready to push.

```bash
# Create or move a bookmark to @- (the last completed commit)
jj bookmark set feat/auth-middleware -r @-

# Track a remote bookmark so local and remote positions stay linked
jj bookmark track feat/auth-middleware@origin

# List local and remote bookmarks
jj bookmark list
```

### Managing a 3-PR Stack

Consider a stack of three dependent changes built on `main`:

```bash
jj new main -m "1/3: add token parser"
# ... edit files ...
jj bookmark create pr-1-parser -r @

jj new -m "2/3: add middleware verification"
# ... edit files ...
jj bookmark create pr-2-middleware -r @

jj new -m "3/3: wire middleware into router"
# ... edit files ...
jj bookmark create pr-3-router -r @
```

Push the entire stack to GitHub/GitLab in one command (for new bookmarks, pass `--allow-new` if required by your `jj` version, or configure `git.push-new-bookmarks = true`):

```bash
jj git push --bookmark pr-1-parser --bookmark pr-2-middleware --bookmark pr-3-router
```

When a reviewer requests a change on PR 1:

```bash
# Edit PR 1 directly (pr-2 and pr-3 rebase automatically)
jj edit pr-1-parser
# ... fix code ...

# Re-push all updated bookmarks in the stack
jj git push --tracked
```

> [!TIP]
> If you don't want to invent bookmark names for single-commit PRs, `jj git push -c @-` automatically generates a `push-<change-id>` bookmark and pushes it to `origin`.

When PR 1 merges on GitHub (via squash-merge or rebase-merge):

```bash
# Fetch updated main and rebase remaining stack (pr-2, pr-3) onto trunk()
jj git fetch
jj rebase -s pr-2-middleware -d 'trunk()'
jj bookmark forget pr-1-parser
jj git push --tracked
```

## Production Guardrails and Failure Modes

### Colocated Repository Drift

In `--colocate` mode, `jj` keeps Git's `HEAD` detached and syncs refs on every `jj` command. Running raw `git checkout`, `git commit`, or `git rebase` bypasses `jj`'s operation log until the next `jj` command imports the Git state.

> [!WARNING]
> Avoid mixing mutating `git` commands (`git commit`, `git reset`, `git rebase`) inside a colocated `jj` repository. Read-only tools (`git status`, `git diff`, IDE Gitlens decorations) are safe, but all history mutations should go through `jj`.

### Preventing Accidental Pushes of WIP or Private Commits

Configure `revsets.immutable-heads` and `git.private-commits` in `~/.config/jj/config.toml` so `jj` blocks rewriting shared history or pushing local-only debug commits:

```toml
[revsets]
immutable-heads = "builtin_immutable_heads() | remote_bookmarks()"

[git]
private-commits = "description(glob:'wip:*') | description(glob:'private:*')"
```

### Conflicted (Divergent) Bookmarks

If a bookmark moves both locally and on `origin` between fetches, `jj` refuses to guess and marks the bookmark as conflicted (`feat/auth??`). Resolve the divergence explicitly before pushing:

```bash
# Inspect both targets of the conflicted bookmark
jj bookmark list

# Point the bookmark to the intended Change ID and push
jj bookmark set feat/auth -r knt
jj git push --bookmark feat/auth
```
