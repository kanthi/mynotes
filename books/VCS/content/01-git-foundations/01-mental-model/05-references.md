---
title: 'References: Branches, Tags, and HEAD'
---

# References: Branches, Tags, and HEAD

References (refs) map human-readable names to immutable object IDs. While `.git/objects/` is append-only and content-addressed, `.git/refs/` is a mutable pointer table that tracks branch tips, release tags, remote state, and the current checkout target.

## Reference Namespaces

| Namespace | Purpose | Mutability |
| :--- | :--- | :--- |
| `refs/heads/<name>` | Local branches | Advances on commit; movable via `reset`, `rebase`, `branch -f` |
| `refs/tags/<name>` | Tags (lightweight or pointing to annotated `tag` objects) | Intended to be static once published |
| `refs/remotes/<remote>/<branch>` | Remote-tracking branches (cached last-seen remote state) | Updated only by `fetch`, `pull`, or `push` |
| `refs/stash` | Most recent stash commit (with history in its reflog) | Updated by `git stash` |
| `refs/notes/*` | Out-of-band annotations attached to commits without changing commit hashes | Updated by `git notes` |
| `HEAD` | Symbolic ref (`ref: refs/heads/main`) or detached raw OID | Updated on `switch`, `checkout`, `commit`, `reset` |

## Symbolic Refs and `HEAD`

`HEAD` normally stores a **symbolic reference** rather than a raw commit hash:

```bash
git symbolic-ref HEAD
```

```text
refs/heads/main
```

When you run `git commit`, Git reads `HEAD`, follows the symbolic ref to `refs/heads/main`, creates a new commit whose parent is the previous value of `refs/heads/main`, and atomically updates `refs/heads/main` to the new commit ID. `HEAD` itself does not change—it still points to `refs/heads/main`.

## Storage Backends: Loose/Packed Refs vs. Reftable

Historically, Git stored each ref as a small text file under `.git/refs/` (**loose refs**) and periodically consolidated them into a single sorted `.git/packed-refs` file. While simple, loose refs suffer from filesystem overhead in repositories with tens of thousands of branches or tags, case-sensitivity bugs on macOS/Windows, and lock contention during concurrent updates.

Modern Git (2.45+) includes the **reftable** backend (`--ref-format=reftable`), an immutable binary table format stored under `.git/reftable/`:

```bash
git init --ref-format=reftable /tmp/reftable-demo
cd /tmp/reftable-demo
git commit --allow-empty -m "init"
git show-ref
```

```text
4b825dc... refs/heads/main
```

Reftable provides:

- **Prefix compression and binary search:** $O(\log N)$ lookups even with 100,000+ refs.
- **Atomic multi-ref transactions:** Multiple branches and tags update in a single atomic table append.
- **Filesystem independence:** Ref names are stored inside binary tables, eliminating macOS/Windows case-folding collisions.

> [!TIP]
> You can inspect or migrate an existing repository to reftable in Git 2.45+ using `git refs migrate --ref-format=reftable` (available in Git 2.46+). Verify third-party tools (such as older IDE plugins or custom hooks) do not read `.git/refs/` directly instead of calling `git show-ref` or `git for-each-ref`.

## Atomic Ref Updates and Reflogs

In automation and hooks, never edit ref files directly. Use `git update-ref` with an expected old OID (compare-and-swap) or transactional `--stdin` blocks to prevent race conditions:

```bash
# Atomic compare-and-swap: update only if current value matches $OLD_OID
git update-ref refs/heads/main "$NEW_OID" "$OLD_OID"
```

Every local ref update is recorded in `.git/logs/` (**reflogs**), logging the old OID, new OID, timestamp, and action (`commit`, `rebase`, `reset`). Reflogs expire locally (default 90 days for reachable entries, 30 days for unreachable) and are never pushed to remotes.

## Failure Modes

> [!WARNING]
> **Failure mode — Directory/File (D/F) ref conflicts:** In the loose-ref backend, `refs/heads/feature` is a file, while `refs/heads/feature/auth` requires `refs/heads/feature/` to be a directory. You cannot have both branches simultaneously in a loose-ref repo; `git branch feature/auth` fails with `cannot lock ref`. Reftable avoids this restriction on disk, though Git still enforces D/F rules for compatibility.

> [!CAUTION]
> **Failure mode — Case-insensitive filesystem collisions:** On macOS (APFS) and Windows (NTFS), creating both `refs/heads/Release` and `refs/heads/release` with loose refs maps both branches to the same file on disk, silently overwriting one branch's pointer. Standardize on lowercase branch names or use the `reftable` backend.

Next, see how refs synchronize across repositories in [The Distributed Model](06-distributed-model.md).
