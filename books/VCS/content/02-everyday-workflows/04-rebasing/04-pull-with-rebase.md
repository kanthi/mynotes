---
title: Pull with Rebase
---

# Pull with Rebase When Your Branch Is Out of Date

`git pull` runs `git fetch` followed by an integration step. By default, Git integrates the remote tracking branch using `git merge`, which creates a merge commit (`Merge branch 'main' of ...`) whenever your local branch and the remote branch have both advanced. Running `git pull --rebase` replaces that merge with a rebase, placing your unpushed local commits cleanly on top of the remote's latest commits.

## What `git pull --rebase` Does

Suppose you committed `X` and `Y` locally on `feature`, while a teammate pushed `C` to `origin/feature`:

```text
      X---Y  feature (local)
     /
A---B---C    origin/feature (fetched)
```

Running `git pull --rebase` executes:

1. `git fetch` updates `origin/feature` to `C`.
2. `git rebase origin/feature` replays `X` and `Y` onto `C`:

```text
A---B---C---X'---Y'  feature (local)
```

No merge commit is created, and `feature` is now strictly ahead of `origin/feature`, ready for a clean `git push`.

## Production Configuration for Daily Pulls

Configure Git globally so `git pull` never creates accidental merge commits, and safely handles uncommitted local edits:

```bash
# Rebase local commits onto the upstream branch by default
git config --global pull.rebase true

# Automatically stash dirty working tree changes before rebase and pop them after
git config --global rebase.autoStash true

# Remove stale remote-tracking branches on fetch/pull
git config --global fetch.prune true
```

### Choosing Between `pull.rebase` Modes

| Setting | Behavior | Best Use Case |
| :--- | :--- | :--- |
| `pull.rebase = true` | Replays local commits linearly on top of upstream. | Standard feature branches and solo local work. |
| `pull.rebase = merges` | Preserves local merge commits instead of flattening them. | Branches where you merged another topic branch locally. |
| `pull.ff = only` | Refuses to pull if branches diverged; only fast-forwards. | Strict `main` branch hygiene where local commits are never made directly. |

> [!TIP]
> On `main`, prefer `git switch main && git pull --ff-only` (or never commit directly to `main`). Use `git pull --rebase` on feature branches where you have unpushed local commits.

## Runnable Example: Synchronizing Two Clones with `pull --rebase`

This script simulates a bare remote repository and two developer clones, demonstrating a diverged push/pull resolved with `git pull --rebase` and `rebase.autoStash`:

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
git init --bare "$workdir/remote.git" -b main

# Developer 1 clones and pushes initial commit
git clone "$workdir/remote.git" "$workdir/dev1"
cd "$workdir/dev1"
git config user.name "Dev1" && git config user.email "dev1@example.com"
echo "v1" > README.md
git add README.md && git commit -m "chore: init"
git push -u origin main

# Developer 2 clones
git clone "$workdir/remote.git" "$workdir/dev2"
cd "$workdir/dev2"
git config user.name "Dev2" && git config user.email "dev2@example.com"
git config rebase.autoStash true

# Dev1 pushes a new commit to main
cd "$workdir/dev1"
echo "dev1-change" > dev1.txt
git add dev1.txt && git commit -m "feat: add dev1 module"
git push

# Dev2 makes a local commit AND leaves an uncommitted edit
cd "$workdir/dev2"
echo "dev2-change" > dev2.txt
git add dev2.txt && git commit -m "feat: add dev2 module"
echo "wip-note" >> README.md

# Pull with rebase + autoStash
git pull --rebase

echo "=== Dev2 history after pull --rebase ==="
git log --oneline --graph
echo "=== Uncommitted change preserved ==="
git status --short
```

Because `rebase.autoStash` is enabled, Git stashes the uncommitted `README.md` edit, rebases `feat: add dev2 module` on top of `feat: add dev1 module`, and pops the stash automatically.

## Failure Modes and Safeguards

- **Flattening local merge commits**: If you merged another branch into your local branch and then run `git pull --rebase` (without `merges`), Git replays every commit from the merged branch linearly onto upstream, often causing repeated conflicts. Use `git pull --rebase=merges` if you have local merge commits.
- **`autoStash` pop conflict**: If the incoming upstream commits modified the same lines as your stashed uncommitted changes, the rebase succeeds, but the automatic `git stash pop` at the end reports a conflict. Git keeps the stash in `git stash list` so you do not lose work—resolve the conflict and run `git stash drop`.
- **Rebasing after an earlier push**: If you already pushed an older version of your branch, and then ran `git pull --rebase` against `origin/main` (e.g., `git pull --rebase origin main`), your local history has diverged from `origin/feature`. Push safely using:

```bash
git push --force-with-lease --force-if-includes
```

`--force-with-lease` verifies that no one else pushed new commits to `origin/feature` since your last fetch, and `--force-if-includes` (Git 2.30+) verifies that any remote commits you are overwriting were actually integrated into your local reflog.

For tracking-branch mechanics and upstream configuration, see [Tracking and Upstream Branches](../06-remotes/06-tracking-and-upstream.md).
