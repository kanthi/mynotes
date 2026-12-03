---
title: Multiple Remotes
---

# Understanding Multiple Remotes

A single local repository can track any number of remotes simultaneously. In open-source contribution, multi-forge mirroring, and enterprise fork-and-pull-request workflows, separating **where you read canonical history** from **where you publish your branches** prevents accidental pushes to protected repositories and keeps your local `main` synchronized with upstream.

## Managing Remotes

`git remote` manages the `[remote "<name>"]` entries in `.git/config`:

```bash
git remote -v                                         # list fetch and push URLs
git remote add upstream git@github.com:org/app.git    # add a second remote
git remote set-url origin git@github.com:me/app.git   # update an existing URL
git remote rename old-name new-name                   # rename remote and refs/remotes/*
git remote remove stale-remote                        # remove remote and its tracking refs
```

Inspecting a remote shows its URLs, tracked branches, and local tracking configuration:

```bash
git remote show upstream
```

## Fork-and-Upstream (Triangular) Workflows

When you fork a repository, you have two remotes with asymmetric roles:

- **`upstream`**: the canonical repository where pull requests land (read-only for contributors).
- **`origin`**: your personal fork where you push feature branches.

```text
  upstream (org/app)  ---[ git fetch upstream ]--->  local clone  ---[ git push origin ]--->  origin (me/app)
```

In a **triangular workflow**, local branches pull from `upstream` and push to `origin`. Configure `remote.pushDefault` so bare `git push` always targets your fork even when a branch tracks `upstream/main`:

```bash
git config remote.pushDefault origin
git switch -c feat/metrics upstream/main
```

### Blocking Accidental Pushes to `upstream`

Even if you have write access to `upstream` (for example, as a maintainer who still opens PRs from a fork), you can disable pushing to `upstream` locally by overriding its push URL with a non-routable sentinel:

```bash
git remote set-url --push upstream DISABLE
```

Running `git push upstream main` now fails immediately on the client before opening a network connection.

## Mirroring Across Multiple Push URLs

If you maintain a repository hosted on two forges (such as GitHub and a self-hosted GitLab or Gitea instance), a single remote can carry multiple `--push` URLs:

```bash
git remote set-url --add --push origin git@github.com:org/repo.git
git remote set-url --add --push origin git@gitlab.internal:org/repo.git
```

Verify with `git remote -v`:

```text
origin  git@github.com:org/repo.git (fetch)
origin  git@github.com:org/repo.git (push)
origin  git@gitlab.internal:org/repo.git (push)
```

A single `git push origin main` pushes sequentially to both targets.

> [!NOTE]
> Adding a `--push` URL replaces the implicit default push URL inherited from `url`. Always add your primary push URL first with `--add --push`, then add secondary mirrors.

## Runnable Example: Triangular Sync with `upstream` and `origin`

```bash
set -euo pipefail
WORK=$(mktemp -d)
cd "$WORK"

# Create canonical upstream and contributor fork
git init --bare upstream.git
git clone --bare upstream.git fork.git

# Seed upstream with an initial commit via a temporary maintainer clone
git clone upstream.git maintainer
cd "$WORK/maintainer"
git config user.name "Maintainer" && git config user.email "m@example.com"
git switch -c main
echo "v1" > app.txt
git add app.txt && git commit -m "chore: seed upstream"
git push -u origin main

# Contributor clones their fork, adds upstream, and configures triangular push
cd "$WORK"
git clone fork.git contributor
cd "$WORK/contributor"
git config user.name "Contributor" && git config user.email "c@example.com"
git remote add upstream "$WORK/upstream.git"
git remote set-url --push upstream DISABLE
git config remote.pushDefault origin
git fetch --all --prune

git remote -v
git switch -c feat/cache upstream/main
echo "cache=true" >> app.txt
git add app.txt && git commit -m "feat: enable cache"
git push -u origin feat/cache
```

`git push -u origin feat/cache` publishes the feature branch to `fork.git`, while `upstream.git` remains untouched and protected against accidental `git push upstream`.

## Failure Modes

- **Syncing `origin/main` instead of `upstream/main`:** If you branch off `origin/main` without first fetching `upstream` and fast-forwarding your fork, your feature branch starts from stale history and accumulates avoidable conflicts. Always branch from `upstream/main` after `git fetch upstream`.
- **Ambiguous branch names across remotes:** Running `git switch feat/x` when both `origin/feat/x` and `upstream/feat/x` exist fails because Git cannot guess which remote to track. Disambiguate with `git switch -c feat/x --track upstream/feat/x`.
- **Split-brain mirrors:** When using multiple `--push` URLs, if the second push fails (for example, due to a transient network outage or branch protection mismatch), the first remote is already updated. Re-run `git push` once the second remote is reachable to restore parity.
