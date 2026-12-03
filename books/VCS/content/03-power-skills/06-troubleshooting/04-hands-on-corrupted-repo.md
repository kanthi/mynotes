---
title: 'Hands-On: Corrupted Repo'
---

# Hands-On: Corrupted Repo

Diagnosing repository corruption requires hands-on practice in a safe sandbox where breaking `.git/` carries zero risk. This lab builds a repository with a remote mirror, deliberately injects three common corruptions—a truncated staging index, a broken branch reference, and a corrupt loose object—and walks through diagnosing and repairing each one.

## Phase 1: Create a Clean Lab Repository

Set up a bare remote and a local working clone with three commits:

```bash
mkdir -p /tmp/corrupt-lab && cd /tmp/corrupt-lab
git init --bare remote.git
git clone remote.git repo
cd repo

git config user.name "Lab Engineer"
git config user.email "lab@example.com"

echo "v1" > app.txt
git add app.txt
git commit -m "feat: initial version"

echo "important config" > settings.conf
git add settings.conf
git commit -m "feat: add settings"

git push -u origin main

# Add a local-only commit not yet pushed to origin
echo "v2" > app.txt
git add app.txt
git commit -m "feat: local unpushed work"
```

Record the current commit and object state so you can verify full recovery at the end:

```bash
git log --oneline --all
git fsck --full --strict
```

Before inducing any damage, take a safety snapshot (standard practice for real incidents):

```bash
cp -a /tmp/corrupt-lab/repo /tmp/corrupt-lab/repo.healthy-ref
```

## Phase 2: Incident 1 — Truncated Staging Index

Simulate an interrupted write to `.git/index` by overwriting it with garbage bytes:

```bash
cd /tmp/corrupt-lab/repo
printf "bad" > .git/index
git status
```

Git immediately aborts with `fatal: index file smaller than expected` (or `bad signature`). Because `.git/index` is only a staging cache, `HEAD` and `.git/objects/` are completely intact.

Repair the index without touching the working directory:

```bash
rm -f .git/index
git reset --mixed HEAD
git status
```

`git status` now reports `nothing to commit, working tree clean` and `Your branch is ahead of 'origin/main' by 1 commit.`

## Phase 3: Incident 2 — Broken `HEAD` and Branch Reference

Simulate a crashed `git update-ref` or truncated branch file by corrupting `.git/refs/heads/main`:

```bash
printf "0000000000000000000000000000000000000000\n" > .git/refs/heads/main
git status
git log --oneline
```

`git log` fails with `fatal: your current branch 'main' does not have any commits yet` or `fatal: bad object HEAD`, even though all three commits still exist in `.git/objects/`.

Diagnose by checking `git fsck` and the reflog file directly:

```bash
git fsck --full
tail -n 3 .git/logs/refs/heads/main
```

The second field on the last line of `.git/logs/refs/heads/main` is the valid commit SHA before the corruption. Restore `refs/heads/main` using that hash (captured dynamically below):

```bash
LAST_GOOD=$(tail -n 1 .git/logs/refs/heads/main | awk '{print $2}')
git update-ref refs/heads/main "$LAST_GOOD"
git log --oneline
```

All three commits, including the unpushed `feat: local unpushed work`, are immediately reachable again.

## Phase 4: Incident 3 — Corrupt Loose Object

Simulate a disk-full crash by truncating a loose object file to zero bytes. First, locate the blob OID for `settings.conf` (which exists on `origin/main`):

```bash
BLOB_OID=$(git rev-parse HEAD:settings.conf)
OBJ_PATH=".git/objects/${BLOB_OID:0:2}/${BLOB_OID:2}"
echo "Target object: $OBJ_PATH"
```

If the object was already packed, unpack or check whether `OBJ_PATH` exists as a loose file. In this fresh repo it is loose; truncate it (making it writable first, since Git stores loose objects read-only `0444`):

```bash
chmod u+w "$OBJ_PATH"
: > "$OBJ_PATH"
git fsck --full
```

`git fsck` outputs:

```text
error: object file .git/objects/xx/yyyy... is empty
fatal: loose object ... is corrupt
```

And `git show HEAD:settings.conf` fails.

### Repair from Remote

Because `settings.conf` was pushed to `origin`, delete the zero-byte loose file and re-fetch from `origin`:

```bash
find .git/objects -type f -empty -delete
git fetch origin --force
```

Wait—why did `git fetch origin` not download the missing blob if `origin/main` already points to the same commit? Because Git's fetch negotiation assumes you already have all objects reachable from `origin/main`. To force Git to re-download objects for an existing ref, either fetch into a temporary clone/bundle or run `git repack` after fetching from a mirror, or recover from the working tree when the file is still on disk:

```bash
# Option A: Reconstruct directly from working-tree file if hash matches
git hash-object -w settings.conf

# Option B: Fetch missing objects from a fresh clone or bundle
git clone --bare /tmp/corrupt-lab/remote.git /tmp/corrupt-lab/rescue.git
git bundle create /tmp/corrupt-lab/rescue.bundle --all -C /tmp/corrupt-lab/rescue.git
```

Verify with `git hash-object -w settings.conf` (or copying the object from `rescue.git` if it wasn't in the working tree), then run the final verification:

```bash
git fsck --full --strict
git show HEAD:settings.conf
git log --oneline --all
```

> [!TIP]
> Notice the fetch-negotiation subtlety in Phase 4: `git fetch` skips objects it believes your `origin/*` refs already have. When repairing a corrupt local object store from a remote, either delete the stale remote-tracking ref (`git update-ref -d refs/remotes/origin/main`) before `git fetch origin`, or fetch from a fresh bundle.

## Cleanup

Remove the temporary sandbox when finished:

```bash
rm -rf /tmp/corrupt-lab
```
