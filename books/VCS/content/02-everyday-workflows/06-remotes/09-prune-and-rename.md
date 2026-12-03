---
title: Prune and Rename
---
# Prune and Rename

Remote-tracking refs (`refs/remotes/origin/*`) are local snapshots of branches that existed on a remote the last time you fetched. When teammates merge pull requests and delete feature branches on the server, `git fetch` does not delete your local `origin/*` refs by default. Over months, those stale refs clutter `git branch -a`, slow down ref resolution, and obscure which branches are actually active.

## Pruning stale remote-tracking refs

### One-off pruning

To delete local remote-tracking refs whose counterparts no longer exist on the remote:

```bash
# Fetch new objects and prune deleted remote branches in one command
git fetch --prune

# Or prune a specific remote without fetching new objects
git remote prune origin
```

Preview what `git remote prune` will remove before committing to it:

```bash
git remote prune --dry-run origin
```

### Automatic pruning on every fetch

Enable `fetch.prune` globally so every `git fetch` and `git pull` automatically removes deleted remote-tracking refs:

```bash
git config --global fetch.prune true
```

> [!WARNING]
> Git also offers `fetch.pruneTags = true`, which deletes **local tags** that no longer exist on the remote during `git fetch`. Only enable `fetch.pruneTags` if your workflow treats the remote as the sole source of truth for tags; otherwise, local-only release or experiment tags will be silently deleted on fetch.

### Cleaning up local branches marked `[gone]`

Pruning removes `refs/remotes/origin/feat-x`, not your local `refs/heads/feat-x`. After pruning, `git branch -vv` marks orphaned local branches with `[gone]`.

List all local branches whose upstream is gone:

```bash
git for-each-ref --format='%(refname:short) %(upstream:track)' refs/heads \
  | awk '$2 == "[gone]" {print $1}'
```

To delete those local branches safely (using `-d`, which refuses to delete branches with unmerged commits):

```bash
git fetch --prune
git for-each-ref --format='%(refname:short) %(upstream:track)' refs/heads \
  | awk '$2 == "[gone]" {print $1}' \
  | xargs -r git branch -d
```

> [!TIP]
> If a PR was **squash-merged** or **rebased** on GitHub/GitLab, `git branch -d` will refuse to delete the local branch because the original commit OIDs are not in `main`. Verify the PR is merged, then remove the branch intentionally with `git branch -D <branch>`.

## Renaming and updating remotes

### Renaming a remote

When you clone a fork and later add the canonical repository, you often rename `origin` to `fork` or `upstream`:

```bash
git remote rename origin fork
```

`git remote rename` atomically updates:
- `[remote "origin"]` to `[remote "fork"]` in `.git/config`
- The fetch refspec (`+refs/heads/*:refs/remotes/fork/*`)
- All `refs/remotes/origin/*` refs to `refs/remotes/fork/*`
- Every `branch.<name>.remote` entry pointing to `origin`

### Changing a remote's URL

To switch from HTTPS to SSH (or update a migrated repository URL) without re-cloning:

```bash
git remote set-url origin git@github.com:org/service.git
git remote -v
```

If you use separate fetch and push URLs (for example, fetching from an anonymous HTTPS mirror and pushing over SSH):

```bash
git remote set-url --push origin git@github.com:org/service.git
```

## Renaming branches locally and remotely

Git has no remote "rename branch" protocol command. Renaming a shared branch is a sequence of four local/remote operations:

```bash
# 1. Rename the local branch
git branch -m old-name new-name

# 2. Push the new name and update upstream tracking
git push -u origin new-name

# 3. Delete the old branch on the remote
git push origin --delete old-name
```

### Updating `origin/HEAD` after a default-branch rename

When a repository's default branch changes on the server (for example, `master` to `main`), your local `refs/remotes/origin/HEAD` may still point to the old name. Refresh it with:

```bash
git remote set-head origin --auto
```

To rename your local default branch to match and point its upstream to `origin/main`:

```bash
git branch -m master main
git fetch origin
git branch -u origin/main main
git remote set-head origin --auto
```

## Common failure modes

- **Deleting the currently checked-out branch**: `git branch -d` fails if `HEAD` points to the branch being deleted. Switch to `main` first (`git switch main`).
- **`git remote rename` fails with `error: Could not rename config section`**: A remote with the target name already exists in `.git/config`. Check `git remote -v` and remove or rename the conflicting remote first.
- **Stale `origin/HEAD` breaks scripts**: Scripts using `origin/HEAD` (such as `git log origin/HEAD..HEAD`) fail with `fatal: ambiguous argument 'origin/HEAD'` after the old default branch is pruned. Run `git remote set-head origin --auto` to repair it.

## Related chapters

- [Multiple Remotes](02-multiple-remotes.md)
- [Tracking branches and upstream: -u, @{u}, and status](06-tracking-and-upstream.md)
- [Refspecs: how fetch and push map names](07-refspecs.md)
