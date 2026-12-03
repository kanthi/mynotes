---
title: The Distributed Model
---

# The Distributed Model

In Git, there is no architectural distinction between a "server" repository and a "client" repository—every clone is a full peer with its own object store, commit DAG, and ref namespace. Collaboration is explicit synchronization of objects and refs between repositories over **remotes**.

## Local Completeness and Remote-Tracking Branches

When you clone a repository, Git configures a remote named `origin` and copies its branches into a separate read-only namespace, `refs/remotes/origin/*`:

- **`refs/heads/main`** — your local branch, which you can commit to, reset, or rebase offline.
- **`refs/remotes/origin/main`** — your local cache of where `main` was on `origin` the last time you synchronized.

Your local `main` and `origin/main` diverge independently whenever you commit locally or teammates push to `origin`. Neither moves automatically in the background.

## Refspecs and Synchronization Mechanics

A **refspec** maps source refs in one repository to destination refs in another using `<src>:<dst>`, with an optional leading `+` to allow non-fast-forward updates:

```bash
# Inspect default fetch refspec
git config --get remote.origin.fetch
```

```text
+refs/heads/*:refs/remotes/origin/*
```

### `fetch` vs. `pull` vs. `push`

| Command | Network Action | Local Branch Effect | Safety Profile |
| :--- | :--- | :--- | :--- |
| `git fetch` | Downloads missing objects and updates `refs/remotes/origin/*` | **None** (safe to run anytime) | Completely non-destructive |
| `git pull --ff-only` | Runs `fetch`, then fast-forwards current branch | Fails cleanly if branches diverged | Recommended default (`git config pull.ff only`) |
| `git pull --rebase` | Runs `fetch`, then replays local commits onto `origin/<branch>` | Rewrites local unpushed commits | Clean linear history; resolve conflicts locally |
| `git push` | Uploads missing objects and updates remote `refs/heads/*` | Updates local `refs/remotes/origin/*` on success | Rejects non-fast-forward updates by default |

> [!TIP]
> Configure `git config --global fetch.prune true` and `git config --global pull.ff only` in production environments. Pruning deletes stale `refs/remotes/origin/*` entries when branches are deleted on the server, and `--ff-only` prevents accidental merge commits when you expected a clean update.

## Wire Protocol v2

Modern Git clients and servers (Git 2.26+ default) communicate over **Git Wire Protocol v2** (`protocol.version = 2`). Unlike v1—where the server dumped its entire ref advertisement (every branch and tag) before the client could speak—v2 lets the client send capability requests first:

- `ls-refs` with prefix filters (fetching only `refs/heads/main` instead of 50,000 CI tags).
- `fetch` with partial-clone `--filter` negotiation and `packfile-uris` for CDN-offloaded clones.
- `object-format` negotiation for SHA-1 vs. SHA-256 repositories.

You can verify protocol v2 negotiation on any remote:

```bash
GIT_TRACE_PACKET=1 git ls-remote --heads origin main 2>&1 | head -n 10
```

## Safe Force-Pushing After Rebase

When you intentionally rewrite a feature branch (for example, `git rebase origin/main` or `git commit --amend`), a normal `git push` fails because the remote branch is not an ancestor of your new tip.

Never use bare `git push --force`. Always use `--force-with-lease` combined with `--force-if-includes` (Git 2.30+):

```bash
git push --force-with-lease --force-if-includes origin feat/auth
```

- `--force-with-lease` verifies that the remote branch still points to the exact commit recorded in your local `refs/remotes/origin/feat/auth` before overwriting it.
- `--force-if-includes` additionally checks that the remote tip is reachable in your local reflog—protecting against cases where a background `git fetch` updated `refs/remotes/origin/feat/auth` without you integrating those commits.

## Failure Modes

> [!CAUTION]
> **Failure mode — Blind `git push --force`:** Overwrites any commits pushed by a teammate or CI bot since your last fetch. Even if you intend to replace the remote branch, `--force-with-lease --force-if-includes` turns silent data loss into a safe rejection.

> [!WARNING]
> **Failure mode — Non-atomic multi-ref pushes:** Pushing multiple branches or tags (`git push origin main v1.2.0`) without `--atomic` can leave the server in a half-updated state if one ref is rejected by a branch-protection rule. Use `git push --atomic` when refs must succeed or fail together.

Next, examine what happens when `HEAD` points directly to a commit instead of a branch in [Detached HEAD: explore history without a branch tip](07-detached-head.md).
