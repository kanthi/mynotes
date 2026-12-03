---
title: Theory
---

# Theory: A Remote is Another Repository Plus a Nickname

A Git remote is not a special server protocol or a centralized database—it is simply a named pointer in `.git/config` to another Git repository, paired with rules that map its branch names into a local read-only namespace. Because every clone holds a full object database, `origin` has no privileged status in Git's data model; it is merely the default nickname `git clone` assigns to the source URL.

## Anatomy of a Remote in `.git/config`

When you clone a repository or run `git remote add`, Git writes a `[remote "<name>"]` stanza to `.git/config`:

```ini
[remote "origin"]
    url = git@github.com:org/service.git
    fetch = +refs/heads/*:refs/remotes/origin/*
```

Two fields define the remote:

- **`url` (and optional `pushurl`):** Where Git connects over SSH, HTTPS, `file://`, or a local filesystem path. Setting a separate `pushurl` lets you fetch over unauthenticated HTTPS and push over SSH, or push to a different repository than you fetch from.
- **`fetch` refspec:** A mapping rule `<src>:<dst>` that tells `git fetch` to copy every branch under `refs/heads/*` on the remote into `refs/remotes/origin/*` locally. The leading `+` allows non-fast-forward updates on those remote-tracking refs.

## Local Branches vs. Remote-Tracking Branches

Git strictly separates **your** branches from its cached snapshot of a remote's branches:

| Namespace | Example | Writable by `git commit`? | Updated by |
| :--- | :--- | :--- | :--- |
| `refs/heads/*` | `main`, `feat/auth` | Yes | `git commit`, `rebase`, `merge`, `reset` |
| `refs/remotes/<remote>/*` | `origin/main` | No (detached `HEAD` if checked out) | `git fetch`, `git pull`, `git push` |

Remote-tracking branches (`refs/remotes/origin/main`) are local, cached bookmarks of where the remote's branches pointed **the last time Git communicated with that remote**. They do not update automatically in the background when a teammate pushes to GitHub or GitLab; they only move when you run `git fetch`, `git pull`, or `git push`.

```text
Remote repo (github.com/org/service)
  refs/heads/main  --->  [C4]

Your local repo
  refs/remotes/origin/main ---> [C3]   (stale until next git fetch)
  refs/heads/main          ---> [C3]   (tracks origin/main)
```

> [!IMPORTANT]
> Checking out `origin/main` directly (`git switch --detach origin/main` or `git checkout origin/main`) puts `HEAD` in a detached state. Git refuses to advance `refs/remotes/origin/main` with local commits because only network operations (`fetch` or `push`) own that namespace.

## How Git Exchanges Objects Over the Wire

Whether the remote lives on a code forge or in `/srv/git/repo.git` on the same machine, Git synchronizes repositories by exchanging missing objects rather than file diffs:

1. **Ref discovery (Protocol v2):** The client asks the server for its advertised refs (filtered to the branches or tags needed).
2. **Negotiation (`want` / `have`):** The client compares the remote's commit SHAs against its local object store and negotiates the minimal set of commits it lacks.
3. **Packfile transfer:** The server builds a compressed packfile containing only the missing commits, trees, and blobs and streams it to the client.

Because `git fetch` only downloads objects and updates `refs/remotes/<remote>/*`, it never touches your working tree, staging index, or current `HEAD`. Integrating those fetched commits into a local branch is always a separate step (`merge`, `rebase`, or `reset`).

## Bare Repositories as Remotes

Shared remotes—including those hosted by GitHub, GitLab, Gitea, or an internal SSH server—are **bare repositories**. A bare repository (`git init --bare`) contains the contents of `.git/` directly at its root (`HEAD`, `objects/`, `refs/`, `config`) and has **no working tree**.

```bash
git init --bare /srv/git/service.git
```

Bare repositories exist so multiple developers can push safely without colliding with checked-out files in a working directory. By default, pushing to a checked-out branch of a **non-bare** repository is rejected (`receive.denyCurrentBranch = refuse`) because updating the branch ref would leave the remote's working tree and index out of sync with `HEAD`.

## Failure Modes

- **Assuming `origin/main` reflects live server state:** Running `git diff main origin/main` without `git fetch` compares against stale local metadata, not what is currently on the server.
- **Treating `origin` as reserved:** Scripts that hardcode `origin` break in multi-remote setups where a team names remotes `upstream` and `fork`. Read `branch.<name>.remote` or use `git remote` instead of assuming `origin`.
- **Pushing to a non-bare working copy:** Attempting to push to a colleague's non-bare clone fails on the checked-out branch; always share via a bare repository or pull from their repo via `git fetch`.
