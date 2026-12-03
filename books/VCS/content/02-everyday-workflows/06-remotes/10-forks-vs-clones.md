---
title: Forks vs Clones
---
# Forks vs Clones

Both **clones** and **forks** copy a Git repository, but they operate at different layers. A **clone** is a Git operation (`git clone`) that creates a local repository on your machine. A **fork** is a hosting-platform operation (GitHub, GitLab, Codeberg, Forgejo) that creates a separate server-side repository under your account or organization, linked to the original repository for pull requests.

## How clones and forks differ

| Dimension | Local Clone (`git clone`) | Server-Side Fork |
| :--- | :--- | :--- |
| **Where it lives** | Your local filesystem (`.git/`). | A remote hosting forge under your namespace. |
| **Access control** | Uses your credentials against the cloned remote. | You own full write/admin rights on the fork, even with read-only access to upstream. |
| **Collaboration unit** | Pushes branches directly to `origin` (if permitted). | Pushes branches to your fork and opens cross-repository Pull/Merge Requests to `upstream`. |
| **CI/CD & secrets** | Runs against the target repo's CI when pushed. | Isolates untrusted PR code from upstream repository secrets and deployment runners. |
| **Storage on server** | N/A (local copy). | Forges typically share immutable Git objects via alternates/object pools while isolating refs. |

## When to branch in one repo vs fork

### Single-repository branching

Use branches inside a single shared repository when contributors belong to the same team or organization and have write access:
- Reviewers can check out branches directly from `origin` without adding extra remotes.
- CI pipelines, preview environments, and branch protection rules apply uniformly.
- Stale branches are cleaned up automatically when PRs merge.

### Fork-based workflows

Use a fork when:
- **Contributing to external open-source projects**: You do not have push access to the upstream repository.
- **Enforcing security boundaries**: Even inside large enterprises (inner-source), forks prevent unreviewed code from accessing production CI secrets or polluting the canonical repository's branch namespace.
- **Running long-lived divergent experiments**: You want a remote backup of experimental branches and tags without cluttering the team's shared `origin`.

## Setting up a triangular fork workflow

In a fork workflow, you pull from `upstream` and push to `origin` (your fork). Configure Git so this happens cleanly without accidental pushes to `upstream`:

```bash
# 1. Clone your fork (sets origin -> your fork)
git clone git@github.com:your-user/project.git
cd project

# 2. Add the canonical repository as upstream
git remote add upstream https://github.com/canonical-org/project.git

# 3. Disable accidental pushes to upstream
git remote set-url --push upstream no_push

# 4. Make origin the default push target even when tracking upstream/main
git config remote.pushDefault origin
```

With this setup, creating a feature branch off `upstream/main` is clean and unambiguous:

```bash
git fetch upstream
git switch -c feat/improve-parser upstream/main
# ... commit changes ...
git push -u origin feat/improve-parser
```

Verify your remote configuration at any time with `git remote -v`:

```text
origin    git@github.com:your-user/project.git (fetch)
origin    git@github.com:your-user/project.git (push)
upstream  https://github.com/canonical-org/project.git (fetch)
upstream  no_push (push)
```

> [!TIP]
> If you use the GitHub CLI, `gh repo fork canonical-org/project --clone` automates forking, cloning, and configuring both `origin` and `upstream` in one command.

## Keeping a fork synchronized

Your fork's `main` branch does not update automatically when `upstream/main` advances. Treat your fork's `main` as a read-only mirror of `upstream/main`—never commit directly to it.

To fast-forward your local `main` and your fork's `main`:

```bash
git fetch upstream
git switch main
git merge --ff-only upstream/main
git push origin main
```

To update an in-progress feature branch onto the latest `upstream/main`:

```bash
git fetch upstream
git switch feat/improve-parser
git rebase upstream/main
git push --force-with-lease origin feat/improve-parser
```

> [!NOTE]
> Many teams skip maintaining `main` on their fork altogether. They branch directly from `upstream/main` locally and push only `feat/*` branches to `origin`.

## Common failure modes

- **Committing directly to your fork's `main`**: When `upstream/main` moves ahead, opening a PR from `your-fork:main` mixes your commits with merge commits. Fix it by moving your commits to a feature branch (`git switch -c feat/my-fix`) and resetting `main` to `upstream/main` (`git reset --hard upstream/main`).
- **Pulling from `origin/main` instead of `upstream/main`**: Results in basing new work on a stale fork snapshot and encountering avoidable merge conflicts when opening a PR.
- **CI secret exposure in `pull_request_target`**: In GitHub Actions, workflows triggered by `pull_request_target` run in the context of the base repository with secret access even for fork PRs. Never check out and execute untrusted fork PR code inside a `pull_request_target` job.

## Related chapters

- [Multiple Remotes](02-multiple-remotes.md)
- [Pull Requests](04-pull-requests.md)
- [Tracking branches and upstream: -u, @{u}, and status](06-tracking-and-upstream.md)
