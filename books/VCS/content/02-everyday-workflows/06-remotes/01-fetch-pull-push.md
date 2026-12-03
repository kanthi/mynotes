---
title: Fetch, Pull, and Push
---

# Remote Mechanics: Fetch, Pull, Push

Daily synchronization with a remote repository relies on three commands: `git fetch` updates your local view of the remote without modifying your work, `git pull` fetches and immediately integrates remote commits into your current branch, and `git push` publishes local commits to the remote.

## `git fetch`: Safe Inspection Before Integration

`git fetch` downloads new commits, trees, blobs, and tags from a remote and updates `refs/remotes/<remote>/*`, while leaving your working tree, index, and local branches untouched.

```bash
git fetch origin            # update origin/* remote-tracking refs
git fetch --all --prune     # update all remotes and delete stale remote-tracking refs
```

Once fetched, you can inspect incoming changes before touching your local branch:

```bash
git log --oneline HEAD..origin/main
git diff HEAD...origin/main
```

Enable automatic pruning globally so deleted remote branches do not linger in `git branch -r`:

```bash
git config --global fetch.prune true
```

## `git pull`: Fetch Plus Integration

`git pull` is a two-step compound command: it runs `git fetch` and then integrates the fetched upstream branch into `HEAD` using either `git merge` or `git rebase`.

Modern 2025-2026 teams avoid Git's legacy merge-on-pull behavior on feature branches because it creates noisy "Merge branch 'main' of ..." commits. Configure your default reconciliation strategy explicitly:

| Setting | Behavior when local and remote diverge | Recommended For |
| :--- | :--- | :--- |
| `git config --global pull.ff only` | Aborts with an error unless a fast-forward is possible | Mainline branches (`main`) where you want explicit control |
| `git config --global pull.rebase true` | Replays local commits on top of the fetched upstream tip | Feature branches and solo work (linear history) |
| `git config --global pull.rebase merges` | Rebases local commits while preserving local merge structure | Complex feature branches with internal merges |

> [!TIP]
> Setting `pull.ff = only` globally and using `git pull --rebase` (or `git fetch && git rebase origin/main`) when you actually intend to replay commits prevents accidental merge commits and forces a conscious decision whenever a branch diverges.

## `git push`: Publishing Local Commits

`git push <remote> <branch>` uploads all objects reachable from `<branch>` that the remote does not yet have, then asks the remote to update its corresponding `refs/heads/<branch>` pointer.

### Setting Upstream Tracking

The first time you push a new local branch, pass `-u` (`--set-upstream`) so Git records the remote branch relationship in `.git/config`:

```bash
git push -u origin feat/rate-limiter
```

In Git 2.37+, you can automate upstream creation for new branches on first push:

```bash
git config --global push.autoSetupRemote true
```

With `push.autoSetupRemote = true`, running `git push` on a newly created branch automatically pushes to `origin/<branch>` and configures tracking without requiring `-u`.

### Fast-Forward Enforcement on Push

A standard `git push` succeeds only if the remote branch pointer can **fast-forward**—meaning the remote's current tip is an ancestor of your pushed commit. If another developer pushed commits to the same branch after your last `fetch`, the server rejects your push:

```text
! [rejected]        main -> main (fetch first)
error: failed to push some refs to 'git@github.com:org/repo.git'
hint: Updates were rejected because the remote contains work that you do not
hint: have locally.
```

To resolve this, fetch and integrate the remote commits first (`git pull --rebase` or `git fetch && git rebase origin/main`), then push again.

## Runnable Example: Bare Remote Sync Cycle

This script sets up a bare remote repository and two local clones (`dev-a` and `dev-b`) to demonstrate `fetch`, `pull --ff-only`, `pull --rebase`, and `push`.

```bash
set -euo pipefail
WORK=$(mktemp -d)
cd "$WORK"

git init --bare remote.git
git clone remote.git dev-a
git clone remote.git dev-b

# dev-a initializes main and pushes
cd "$WORK/dev-a"
git config user.name "Dev A" && git config user.email "a@example.com"
git switch -c main
echo "init" > README.md
git add README.md && git commit -m "chore: initial commit"
git push -u origin main

# dev-b pulls main and pushes a commit
cd "$WORK/dev-b"
git config user.name "Dev B" && git config user.email "b@example.com"
git switch -c main
git pull --ff-only origin main
echo "from b" >> README.md
git add README.md && git commit -m "docs: add note from B"
git push -u origin main

# dev-a makes a concurrent commit and hits non-fast-forward rejection
cd "$WORK/dev-a"
echo "from a" > notes.txt
git add notes.txt && git commit -m "docs: add notes from A"
git push || echo "Push rejected as expected; rebasing onto origin/main..."

git pull --rebase
git push
git log --oneline --graph
```

## Failure Modes

- **Dirty working tree during `git pull --rebase`:** Rebase refuses to start if you have uncommitted changes. Either commit your work, stash it, or configure `rebase.autoStash = true` so Git stashes and re-applies uncommitted edits automatically.
- **Divergent branches error on `git pull`:** Current Git versions abort `git pull` when `pull.ff` and `pull.rebase` are unset and branches have diverged (`fatal: Need to specify how to reconcile divergent branches`). Set `pull.ff = only` or `pull.rebase = true` in your global config.
- **Stale remote-tracking branches after PR merges:** Without `fetch.prune = true` (or `git fetch -p`), `git branch -r` accumulates deleted feature branches, making branch listings noisy and occasionally causing ref-prefix collisions (such as `feat/foo` blocking `feat/foo/bar`).
