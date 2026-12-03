---
title: Common Error Patterns
---

# Common Error Patterns

Git error messages point directly to which persistence layer failed: lock files, the staging index, reference pointers, the object database, or remote synchronization. Matching the exact error text to its underlying layer avoids destructive workarounds like deleting `.git` and re-cloning.

## Lock File Collisions

```text
fatal: Unable to create '/repo/.git/index.lock': File exists.

Another git process seems to be running in this repository, e.g.
an editor opened by 'git commit'. Please make sure all processes
are terminated then try again. If it still fails, a git process
may have crashed in this repository earlier:
remove the file manually to continue.
```

**Root cause:** Git uses atomic lock files (`index.lock`, `HEAD.lock`, `refs/heads/main.lock`, `packed-refs.lock`) to serialize writes. A crashed Git process, killed IDE plugin, or concurrent background `git status` leaves the lock file behind.

**Fix:** Confirm no Git process is actually running before removing the lock:

```bash
ps aux | grep '[g]it'
rm -f .git/index.lock
```

> [!WARNING]
> Never delete `.git/index.lock` while an active `git rebase`, `git gc`, or IDE Git background task is running; concurrent index writes cause index corruption.

## Dubious Ownership (`safe.directory`)

```text
fatal: detected dubious ownership in repository at '/srv/app'
To add an exception for this directory, call:

    git config --global --add safe.directory /srv/app
```

**Root cause:** Introduced in Git 2.35.2 to block local privilege escalation when running Git in a directory owned by another user (common in Docker containers, CI runners, `sudo` sessions, or shared `/srv` mounts).

**Fix:** Either align filesystem ownership (`chown -R $(id -u):$(id -g) /srv/app`) or explicitly trust the path in Git configuration:

```bash
git config --global --add safe.directory /srv/app
```

In ephemeral CI containers where UIDs differ dynamically, `git config --system --add safe.directory '*'` is standard, though it should never be set on multi-user workstations.

## Corrupt or Truncated Staging Index

```text
fatal: index file smaller than expected
```

or:

```text
error: bad signature 0x00000000
fatal: index file corrupt
```

**Root cause:** `.git/index` was truncated during a power loss, out-of-disk condition, or killed process. Because the index is only a cache of the staging area, commits and working-tree files are unaffected.

**Fix:** Delete `.git/index` and rebuild it from `HEAD` without touching the working tree:

```bash
rm -f .git/index
git reset --mixed HEAD
```

Any files you had previously staged (`git add`) will appear as unstaged modifications in `git status` and can be re-staged normally.

## Empty or Corrupt Loose Objects

```text
error: object file .git/objects/3b/18e512dba79e4c8300dd08aeb37f8e728b8dad is empty
fatal: loose object 3b18e512dba79e4c8300dd08aeb37f8e728b8dad (stored in .git/objects/3b/18e512dba79e4c8300dd08aeb37f8e728b8dad) is corrupt
```

**Root cause:** A disk-full error or system crash occurred while Git was writing a loose object. Zero-byte loose files take precedence over packed copies and block `git status`, `git log`, and `git fsck`.

**Fix:** Remove empty zero-byte loose files, then re-fetch from the remote or re-hash working-tree files:

```bash
find .git/objects -type f -empty -delete
git fetch --all
git fsck --full
```

If the empty object was a newly created local commit or blob never pushed to a remote, see [Recovery Procedures](03-recovery-procedures.md) for object reconstruction.

## Broken `HEAD` or Missing Branch Reference

```text
fatal: bad object HEAD
```

or:

```text
error: refs/heads/main does not point to a valid object!
```

**Root cause:** `HEAD` points to a nonexistent commit, an empty ref file, or a corrupted ref pointer.

**Fix:** Inspect `.git/HEAD` and `.git/logs/refs/heads/<branch>` to locate the last valid commit OID, then reset the ref:

```bash
cat .git/HEAD
tail -n 5 .git/logs/HEAD
git update-ref refs/heads/main <last-good-oid>
git symbolic-ref HEAD refs/heads/main
```

## Non-Fast-Forward Push Rejection

```text
! [rejected]        main -> main (non-fast-forward)
error: failed to push some refs to 'origin'
hint: Updates were rejected because the tip of your current branch is behind
hint: its remote counterpart.
```

**Root cause:** Remote `origin/main` has commits not present in your local `main`.

**Fix:** For normal shared branches, integrate upstream changes with `git pull --rebase`. For intentionally rewritten feature branches, use `--force-with-lease` (never bare `--force`) so Git aborts if someone else pushed commits you have not fetched:

```bash
git push --force-with-lease origin feature/auth
```

If you see `(stale info)` with `--force-with-lease`, run `git fetch origin` first so your remote-tracking ref reflects the current remote tip, inspect the incoming commits, and push again.

## Unrelated Histories on Merge or Pull

```text
fatal: refusing to merge unrelated histories
```

**Root cause:** The two branches share no common ancestor commit (for example, merging a freshly initialized local repo with a GitHub repo that was initialized with a `README.md`).

**Fix:** If merging the two roots is intentional, pass `--allow-unrelated-histories` explicitly:

```bash
git pull origin main --allow-unrelated-histories
```

## Summary Lookup Table

| Error Pattern | Damaged Layer | First Diagnostic Command |
| :--- | :--- | :--- |
| `Unable to create '...index.lock'` | Concurrency lock | `ps aux \| grep '[g]it'` |
| `detected dubious ownership` | Filesystem UID check | `ls -ld .git` |
| `index file smaller than expected` | `.git/index` | `ls -lh .git/index` |
| `object file ... is empty` | `.git/objects/` | `find .git/objects -type f -empty` |
| `bad object HEAD` | `HEAD` / branch ref | `cat .git/HEAD && tail .git/logs/HEAD` |
| `non-fast-forward` / `stale info` | Remote ref divergence | `git fetch origin && git log HEAD..origin/main` |
