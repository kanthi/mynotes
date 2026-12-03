---
title: Worktree Locks and prune
---
# Worktree Locks and prune

Linked worktrees rely on a two-way filesystem link between the main `.git/worktrees/<name>/` directory and the linked working directory's `.git` file. When a linked worktree lives on removable media, a network mount, or a directory moved outside Git, maintenance commands like `git worktree prune` and `git gc` need explicit safeguards so they do not delete active metadata.

## Locking Worktrees (`lock` and `unlock`)

By default, if Git runs `git worktree prune` (or `git gc` triggers automatic pruning) and sees that a linked worktree's path does not exist on disk, Git assumes the directory was manually deleted and removes `.git/worktrees/<name>/`.

If a worktree is intentionally unavailable—for example, on an unmounted external SSD, an offline NFS/SMB share, or a suspended container volume—lock it to prevent pruning:

```bash
git worktree lock --reason "Stored on external NVMe drive" /mnt/ssd/repo-experiment
```

Check lock status with `git worktree list`:

```bash
git worktree list
```

```text
/home/dev/repo                 a1b2c3d [main]
/mnt/ssd/repo-experiment       e4f5a6b [feat/exp] locked
```

Inspecting `git worktree list --porcelain` prints the full lock reason:

```text
worktree /mnt/ssd/repo-experiment
HEAD e4f5a6b1234567890abcdef1234567890abcdef12
branch refs/heads/feat/exp
locked Stored on external NVMe drive
```

Under the hood, locking simply writes `.git/worktrees/<name>/locked` containing the optional reason text. When the volume is permanently retired or you want to remove the worktree, unlock it first:

```bash
git worktree unlock /mnt/ssd/repo-experiment
```

> [!NOTE]
> Even a locked worktree can be removed forcibly with a double `-f`: `git worktree remove -f -f <path>`. A single `-f` overrides dirty working trees, while `-f -f` overrides both dirty state and a lock file.

## Cleaning Stale Metadata with `prune`

If you deleted a linked worktree directory with `rm -rf` instead of `git worktree remove`, its administrative directory in `.git/worktrees/<name>/` becomes stale and keeps its branch locked against checkout elsewhere.

Always preview what `prune` will delete using `--dry-run` (`-n`) and `--verbose` (`-v`):

```bash
git worktree prune --dry-run --verbose
```

```text
Removing worktrees/repo-old: gitdir file points to non-existent location
```

Run the actual prune once verified:

```bash
git worktree prune --verbose
```

### Expiration Window (`--expire` and `gc.worktreePruneExpire`)

`git worktree prune` accepts `--expire <time>` (for example, `--expire 2.weeks.ago`).
- When invoked manually as `git worktree prune`, the default is `now`, immediately removing any unlocked worktree whose path is missing.
- When invoked automatically by `git gc`, Git uses `gc.worktreePruneExpire` (which defaults to `3.months.ago`), giving you a three-month grace period before stale worktree metadata is purged automatically.

```bash
# Extend the automatic gc grace period to 6 months
git config --global gc.worktreePruneExpire "6 months ago"
```

## Repairing Moved Worktrees with `repair`

If someone moves a linked worktree—or moves the main repository itself—using OS `mv` instead of `git worktree move`, the two-way pointers break:
- `.git/worktrees/<name>/gitdir` still points to the old worktree path.
- `<new-worktree>/.git` still points to the old `.git/worktrees/<name>` path (if the main repo moved).

Restore both links with `git worktree repair`:

```bash
# Run from the main repository, passing the new path(s) of any moved linked worktrees
git worktree repair /new/path/to/repo-oauth
```

If you moved the **main** repository directory, run `git worktree repair` inside the moved main repository (passing all linked worktree paths if any linked worktree also moved, or no arguments if only the main repository moved and the linked worktrees' `.git` files can still be reached via `.git/worktrees/*/gitdir`):

```bash
cd /new/path/to/main-repo
git worktree repair
```

> [!WARNING]
> Do not run `git worktree prune` after moving a worktree with `mv` before running `git worktree repair`. Because the old path no longer exists, `prune` will delete `.git/worktrees/<name>/`—including the worktree's `index` and `HEAD` state—making `repair` impossible afterward.

## Common Failure Modes

- **Forgotten locks blocking branch deletion or reuse**: A locked, missing worktree still holds its branch checked out. `git branch -d <branch>` and `git worktree add <other> <branch>` will fail until you `unlock` and `prune` (or `remove -f -f`).
- **Relative vs. absolute paths in `.git`**: Since Git 2.48, `git worktree` increasingly supports relative paths in `gitdir` links (`worktree.useRelativePaths = true`) so moving an entire parent folder containing both the main repo and linked worktrees keeps working without `repair`. On older Git versions, moving the parent folder breaks absolute `gitdir` paths and requires `git worktree repair`.
- **Running `prune` on CI agents with mounted caches**: If a CI runner mounts ephemeral worktrees at paths that disappear between jobs, run `git worktree prune` at job startup before creating new worktrees so leftover branch locks from crashed jobs do not block the pipeline.
