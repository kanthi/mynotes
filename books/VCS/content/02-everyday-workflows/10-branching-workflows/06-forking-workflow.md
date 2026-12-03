---
title: The Forking Workflow
---

# The Forking Workflow

When contributors do not have—and should not have—write access to the canonical repository, Git's distributed model enables **the forking workflow**. Instead of pushing topic branches to the shared repository, each contributor maintains a personal server-side copy (a **fork**), pushes branches there, and opens a cross-repository Pull Request (PR) back to the canonical repository. This is the standard workflow for open-source projects, external contractors, and large "inner-source" enterprises.

## Remote Topology: `origin` vs. `upstream`

A forking setup uses two remotes in your local clone:

- **`origin`**: Your writable personal fork (`git@github.com:your-user/project.git`).
- **`upstream`**: The canonical read-only repository (`https://github.com/org/project.git`).

```text
  [upstream repo]  (read-only for contributor; protected main)
       │      ▲
  fetch│      │ Pull Request (cross-repo)
       ▼      │
  [local clone] ──push──▶ [origin fork] (writable by contributor)
```

## Step-by-Step Contributor Setup

After forking the repository on your Git host, clone your fork and add `upstream`:

```bash
# 1. Clone your writable fork as origin
git clone git@github.com:your-user/project.git
cd project

# 2. Add the canonical repository as upstream
git remote add upstream https://github.com/org/project.git

# 3. Disable accidental pushes to upstream (safety guard)
git remote set-url --push upstream DISABLE

# 4. Verify remote configuration
git remote -v
# origin    git@github.com:your-user/project.git (fetch)
# origin    git@github.com:your-user/project.git (push)
# upstream  https://github.com/org/project.git (fetch)
# upstream  DISABLE (push)
```

Setting the push URL of `upstream` to `DISABLE` guarantees that an accidental `git push upstream main` fails immediately locally even if you happen to have maintainer permissions.

## Daily Sync, Branch, and PR Cycle

Keep your local `main` as an untouched mirror of `upstream/main`. Never commit directly to `main` in a fork.

```bash
# 1. Fetch latest canonical history and fast-forward local main
git fetch upstream --prune
git switch main
git merge --ff-only upstream/main

# 2. Push synced main to your fork (optional, keeps fork UI clean)
git push origin main

# 3. Create a topic branch from updated main
git switch -c fix/retry-backoff main

# 4. Commit your changes and push to your fork (origin)
git add .
git commit -m "fix: add exponential backoff to webhook client"
git push -u origin fix/retry-backoff
```

### Updating a PR After `upstream/main` Moves

If maintainers request changes or `upstream/main` advances while your PR is open, rebase your topic branch onto `upstream/main` and force-push safely to your fork:

```bash
git fetch upstream
git switch fix/retry-backoff
git rebase upstream/main

# Safe force-push: aborts if someone else (e.g., a maintainer) pushed to your PR branch
git push --force-with-lease origin fix/retry-backoff
```

> [!TIP]
> Always use `--force-with-lease` instead of `--force` when updating a fork PR. Maintainers often push minor fixup commits directly to contributor PR branches (when "Allow edits from maintainers" is enabled); `--force` would silently overwrite their commits.

## Maintainer Workflow: Checking Out Fork PRs Locally

Maintainers can fetch and test any contributor's PR locally without adding each contributor's fork as a permanent remote, using the server's special `pull/<id>/head` ref:

```bash
# Fetch PR #42 from upstream into a local branch named pr-42
git fetch upstream pull/42/head:pr-42
git switch pr-42

# Run tests locally, then clean up when done
git switch main
git branch -D pr-42
```

On GitHub, `gh pr checkout 42` automates this fetch-and-switch flow and tracks the contributor's fork branch if edits are allowed.

## CI/CD Security Boundaries for Fork PRs

Because anyone on the internet (or any contractor) can open a PR from a fork, **fork PRs are untrusted code execution**. Modern CI systems enforce strict isolation rules:

- **Secrets are withheld**: Standard `pull_request` workflows do not expose repository secrets (deploy keys, cloud tokens, signing keys) to fork PR jobs, and `GITHUB_TOKEN` is downgraded to read-only.
- **First-time contributor approval**: Pipelines pause CI execution for first-time external contributors until a maintainer clicks "Approve and run," preventing cryptomining or runner abuse.
- **Never checkout untrusted fork code inside privileged triggers**: Triggers like GitHub Actions `pull_request_target` run in the context of the base repository *with* write tokens and secrets. Checking out `github.event.pull_request.head.sha` inside a `pull_request_target` job is a critical vulnerability that allows attackers to exfiltrate secrets via modified build scripts or tests.

> [!CAUTION]
> Keep untrusted build/test execution in read-only `pull_request` workflows. Use privileged `pull_request_target` workflows only for metadata operations (labeling, commenting) without checking out or executing code from the fork.

## Failure Modes

- **Committing directly to `main` on the fork**: Diverges `origin/main` from `upstream/main`, turning every future sync into a merge conflict. Reset `main` with `git switch main && git reset --hard upstream/main` (after saving any accidental commits onto a new branch first).
- **Stale fork PRs failing `merge --ff-only`**: If `upstream/main` moved, rebase your topic branch onto `upstream/main` rather than merging `upstream/main` back into your topic branch, keeping the PR diff clean for reviewers.
- **Submodule or LFS URLs failing across forks**: Relative submodule URLs (`../lib.git`) in `.gitmodules` resolve relative to the fork's namespace (`your-user/lib.git`) instead of `org/lib.git` if the contributor hasn't forked the submodule too.

## Related Chapters

- [Forks vs. Clones](../06-remotes/10-forks-vs-clones.md) covers the underlying remote mechanics.
- [Choosing a Strategy](05-choosing-a-strategy.md) compares the forking workflow against shared-repo models.
