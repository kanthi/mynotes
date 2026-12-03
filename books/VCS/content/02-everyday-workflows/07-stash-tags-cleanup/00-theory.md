---
title: Theory
---
# Theory: Stash is Commits; a Tag is a Name Meant to Stay Put

Stashes and tags solve opposite problems in repository lifecycle management. A **stash** is an ephemeral checkpoint for unfinished work that should not become part of permanent history. A **tag** is an immutable milestone pointer intended to stay fixed forever. Both, however, are implemented using the exact same primitives: Git objects and references.

## How a stash lives in the object graph

`git stash` does not store diffs in a proprietary side-file. When you run `git stash push`, Git writes normal tree and commit objects into `.git/objects/` and updates a single reference: `refs/stash`.

Specifically, a stash entry is a commit with **two or three parents**:
1. **Parent 1 (`^1`)**: The `HEAD` commit you were on when you stashed.
2. **Parent 2 (`^2`)**: A commit capturing the state of your **staging area (index)** at the moment you stashed.
3. **Parent 3 (`^3`, optional)**: Present only when you pass `-u` (`--include-untracked`) or `-a` (`--all`). Its tree contains the untracked (or ignored) files that were in your working tree.

The stash commit's own tree records the **working tree** state. Because `refs/stash` is a single reference, Git stores older stashes (`stash@{1}`, `stash@{2}`, ...) in the **reflog** of `refs/stash`, not as separate refs.

```text
HEAD (commit A) <───────┐
  ▲                     │
  │                     │
index commit (I) ◄── stash commit (W) ◄── refs/stash (reflog: stash@{0})
                        │
                        ▼ (optional, with -u / -a)
                  untracked commit (U)
```

This design explains two crucial properties of stashes:
- **Stashes are local and non-transferable by default**: `git push` and `git fetch` never transfer `refs/stash`.
- **Stashes are subject to reflog expiration**: Dropping or clearing a stash removes its reflog entry; once `gc.reflogExpire` passes, `git gc` deletes the underlying commit and blob objects permanently.

## How tags work: lightweight vs annotated

A tag in `refs/tags/` marks a specific point in history—typically a release (`v2.4.0`), a deployment snapshot, or a baseline for `git bisect`. Git supports two distinct tag types:

| Property | Lightweight Tag (`git tag v1.0`) | Annotated Tag (`git tag -a v1.0 -m "..."`) |
| :--- | :--- | :--- |
| **Object created** | None (writes only a 40-hex OID file in `refs/tags/`). | Creates a full `tag` object in `.git/objects/`. |
| **Metadata** | None. | Tagger name/email, timestamp, message, and optional GPG/SSH signature. |
| **Verification** | Cannot be signed or verified. | Can be cryptographically verified with `git tag -v`. |
| **Use case** | Temporary local bookmarks. | Public releases, CI/CD triggers, reproducible builds. |

> [!IMPORTANT]
> Always use **annotated** tags (`git tag -a` or signed `git tag -s`) for releases and shared milestones. Commands like `git describe` ignore lightweight tags by default unless `--tags` is explicitly passed.

## Why tags are meant to stay put

Unlike branches—which advance with every new commit—tags are contracts with downstream consumers, build systems, and package managers (Go modules, Cargo, npm, container registries).

If you delete and recreate a tag on a remote (`git push --force origin v2.4.0`), `git fetch` in existing clones **does not update** the local `v2.4.0` tag by default. Teammates and CI caches silently continue building the old commit while thinking they have the new `v2.4.0`. When a release tag contains a mistake, the standard practice is to leave the broken tag intact (or yank the release in the package registry) and cut a new patch tag (`v2.4.1`).

## Cleanup and garbage collection

Every deleted branch, dropped stash, amended commit, and rebased history leaves behind **unreachable objects** in `.git/objects/`. Git deliberately delays deleting these objects so you can recover from mistakes via the reflog.

Two maintenance mechanisms control repository size over time:
- **Reflog pruning**: `git reflog expire` removes reflog entries older than `gc.reflogExpire` (default 90 days for reachable commits, 30 days for unreachable commits).
- **Garbage collection (`git gc` / `git maintenance`)**: Packs loose objects into packfiles, updates `commit-graph` and `packed-refs`, and deletes objects that have been unreachable longer than `gc.pruneExpire` (default 2 weeks).

## Related chapters

- [Stash Mechanics, Including Patch Stashes](01-stash.md)
- [Tags](02-tags.md)
- [Cleanup](03-cleanup.md)
