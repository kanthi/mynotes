---
title: 'Refspecs: how fetch and push map names'
---
# Refspecs: how fetch and push map names

A **refspec** is Git's mapping rule between reference names in a remote repository and reference names in your local repository. Every `git fetch` and `git push` uses refspecs—either explicitly on the command line or implicitly from `.git/config`.

## Anatomy of a refspec

A refspec has the form:

```text
[+]<src>:<dst>
```

- `+` (optional): Allows non-fast-forward updates (overwriting `<dst>` even when it is not an ancestor of `<src>`). Without `+`, Git rejects non-fast-forward ref updates.
- `<src>`: The source reference (or glob pattern) in the **sending** repository. For `fetch`, `<src>` lives on the remote. For `push`, `<src>` lives locally.
- `<dst>`: The destination reference (or glob pattern) in the **receiving** repository. For `fetch`, `<dst>` is local. For `push`, `<dst>` is on the remote.

In `.git/config`, a standard clone configures `origin` with:

```ini
[remote "origin"]
	url = git@github.com:org/service.git
	fetch = +refs/heads/*:refs/remotes/origin/*
```

Read that line from left to right:
1. Take every branch under `refs/heads/` on `origin`.
2. Map it to the matching name under `refs/remotes/origin/` locally.
3. Allow non-fast-forward updates (`+`) on those remote-tracking refs so force-pushes by teammates update your `origin/*` view without failing.

Because `fetch` writes to `refs/remotes/origin/*` rather than `refs/heads/*`, `git fetch` never mutates your local working branches.

## Fetch refspecs in practice

### Single-branch and selective fetching

Cloning with `--single-branch` writes a narrow fetch refspec so `git fetch` only transfers one branch:

```ini
[remote "origin"]
	url = git@github.com:org/service.git
	fetch = +refs/heads/main:refs/remotes/origin/main
```

To expand a single-branch clone later to track all branches:

```bash
git config remote.origin.fetch "+refs/heads/*:refs/remotes/origin/*"
git fetch origin
```

### Negative refspecs

Introduced in Git 2.29, negative refspecs start with `^` and exclude matching refs from a wildcard fetch. They take only a source pattern (no colon):

```ini
[remote "origin"]
	url = git@github.com:org/monorepo.git
	fetch = +refs/heads/*:refs/remotes/origin/*
	fetch = ^refs/heads/ci-tmp-*
	fetch = ^refs/heads/renovate/*
```

In large monorepos with thousands of automated bot branches, negative refspecs dramatically reduce `git fetch` negotiation time and local `packed-refs` bloat.

### Fetching pull request and merge request refs

Hosting platforms store pull requests and merge requests under custom ref namespaces on the server. Adding a fetch refspec lets you inspect any PR locally without adding contributor remotes:

```bash
# GitHub pull requests (read-only heads)
git config --add remote.origin.fetch "+refs/pull/*/head:refs/remotes/origin/pr/*"

# GitLab merge requests
git config --add remote.origin.fetch "+refs/merge-requests/*/head:refs/remotes/origin/mr/*"

git fetch origin
git switch --detach origin/pr/412
```

> [!WARNING]
> Do not add `+refs/pull/*/head:...` on repositories with tens of thousands of historical PRs unless you pair it with a specific PR number on the command line (such as `git fetch origin pull/412/head:pr-412`). Fetching every historical PR ref downloads megabytes of unreachable or stale objects.

## Push refspecs in practice

### Mapping local names to different remote names

When your local branch name differs from the remote target, specify `<src>:<dst>` directly:

```bash
# Push local HEAD to the remote branch refs/heads/release/2.4
git push origin HEAD:refs/heads/release/2.4
```

Writing `refs/heads/` explicitly on `<dst>` matters when the destination branch does not yet exist on the remote. Without `refs/heads/`, Git can fail to guess whether you meant a branch or a tag if an ambiguous ref exists.

### Deleting remote refs with an empty `<src>`

Leaving `<src>` empty pushes "nothing" to `<dst>`, which deletes the remote ref:

```bash
git push origin :old-feature
```

Modern Git provides `--delete` (`-d`) as a readable equivalent, which translates internally to the empty-source refspec:

```bash
git push origin --delete old-feature
```

### Wildcard and mirror pushes

You can configure explicit push refspecs in `.git/config`, though most workflows rely on `push.default = simple` (the default since Git 2.0). For automated mirroring between two servers, `--mirror` uses `+refs/*:refs/*` (branches, tags, notes, and remote refs):

```bash
git push --mirror backup-remote
```

> [!CAUTION]
> Never run `git push --mirror` from a normal working clone to a shared remote. `--mirror` pushes all refs including `refs/remotes/*` and deletes any ref on the destination that does not exist locally.

## Interaction with `push.default`

When you run `git push` with no refspec argument, Git synthesizes a refspec according to `push.default`:

| Setting | Synthesized refspec behavior | Typical use |
| :--- | :--- | :--- |
| `simple` (default) | Pushes current branch to `@{u}` only if local and remote names match. | Everyday team development; prevents accidental pushes to differently named upstreams. |
| `current` | Pushes current branch to `refs/heads/<current-branch-name>`. | Works well with `push.autoSetupRemote = true`. |
| `upstream` | Pushes current branch to `@{u}` even if local and remote branch names differ. | Working on local `work` tracking `origin/feature-x`. |
| `nothing` | Refuses parameterless `git push`; requires an explicit refspec. | High-control production or release engineering environments. |

## Common failure modes

- **Omitting `refs/heads/` when creating a new remote branch**: `git push origin HEAD:new-name` works if `new-name` is unambiguous, but `git push origin HEAD:refs/heads/new-name` is always unambiguous.
- **Using `+` on shared branches instead of `--force-with-lease`**: Running `git push origin +feat/x` unconditionally overwrites the remote branch, discarding teammates' commits. Use `git push --force-with-lease` after rebasing.
- **Negative refspec syntax errors**: Writing `^refs/heads/tmp/*:refs/remotes/origin/tmp/*` fails because negative refspecs must not contain a `:dst` part.

## Related chapters

- [Tracking branches and upstream: -u, @{u}, and status](06-tracking-and-upstream.md)
- [Force Push](03-force-push.md)
- [Prune and Rename](09-prune-and-rename.md)
