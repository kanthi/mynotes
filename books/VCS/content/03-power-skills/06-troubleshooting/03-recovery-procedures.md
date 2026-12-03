---
title: Recovery Procedures
---

# Recovery Procedures

Repository recovery follows a strict rule: **preserve the damaged state before mutating anything.** Every repair command that modifies `.git/` can overwrite the last remaining pointer or object if misapplied.

## Step 0: Snapshot Before Repair

Before running `reset`, `fsck`, `update-ref`, or `rm` inside `.git/`, create a byte-for-byte backup of the repository:

```bash
cp -a /path/to/repo /path/to/repo.backup-$(date +%Y%m%d-%H%M%S)
```

Work inside the original directory (or a second copy) so you can always revert to the pre-repair snapshot if a procedure goes wrong.

> [!CAUTION]
> Never run `git gc --prune=now`, `git prune`, or `git clean -fd` during recovery. Those commands permanently delete unreachable objects and untracked working-tree files.

## Procedure 1: Recovering Lost Commits After `reset --hard` or `branch -D`

When a branch is deleted or hard-reset, the commit objects stay in `.git/objects/` and their history remains in `.git/logs/`.

1. Inspect the reflog for `HEAD` or the deleted branch:

```bash
git reflog --date=iso
```

2. Identify the commit hash prior to the destructive command (for example `a1b2c3d` at `HEAD@{2}`), inspect it with `git show`, and recreate a branch at that point:

```bash
git show --stat a1b2c3d
git branch recovered-work a1b2c3d
```

If reflogs were expired or disabled (such as in a bare repo), search dangling commits with `git fsck`:

```bash
git fsck --lost-found
git log --oneline --no-walk $(ls .git/lost-found/commit/)
```

## Procedure 2: Recovering Staged Files Lost Before Any Commit

If you ran `git add` on new files and then ran `git reset --hard` before committing, no commit object or reflog entry exists for those files. However, `git add` already wrote their contents as blob objects into `.git/objects/`.

1. Find all dangling blobs (sorted by modification time on loose object files to surface recent edits):

```bash
git fsck --unreachable --no-reflogs | awk '/unreachable blob/ {print $3}'
```

2. Inspect recent loose objects directly to locate the file contents:

```bash
find .git/objects/?? -type f -mmin -60 -printf '%T@ %p\n' | sort -nr | head -n 20
```

Convert a path like `.git/objects/ab/cdef1234...` to OID `abcdef1234...` and read it:

```bash
git cat-file -p abcdef1234... > recovered-file.txt
```

## Procedure 3: Repairing a Corrupt `.git/index`

When `git status` fails with `index file corrupt` or `index file smaller than expected`:

```bash
# Back up the broken index just in case, then remove it
mv .git/index /tmp/broken-index.bak
git reset --mixed HEAD
git status
```

`git reset --mixed HEAD` reads the tree of `HEAD` and writes a clean `.git/index` without modifying any files in your working directory.

## Procedure 4: Repairing Corrupt Loose Objects or Packfiles

When `git fsck --full` reports `corrupt` or `missing` objects:

1. **Delete zero-byte loose objects** created by interrupted writes:

```bash
find .git/objects -type f -empty -delete
```

2. **Re-fetch from a healthy remote** if the objects exist upstream:

```bash
git fetch --all --force
git fsck --full
```

3. **Transplant objects from a colleague's clone** if the missing objects were local-only or the remote is unavailable. On the healthy clone, pack all reachable objects or copy the specific loose object:

```bash
# On the healthy clone: unpack or locate the missing OID
git cat-file -t <missing-oid>
# Or create a complete bundle of the healthy repo
git bundle create /tmp/healthy.bundle --all
```

In the damaged repository, fetch the missing objects from the bundle:

```bash
git fetch /tmp/healthy.bundle '*:*'
git fsck --full
```

4. **Recover intact objects from a damaged packfile** when no remote or peer copy exists:

```bash
mkdir -p /tmp/quarantine
mv .git/objects/pack/pack-<id>.* /tmp/quarantine/
git unpack-objects -r < /tmp/quarantine/pack-<id>.pack
git fsck --full
```

## Procedure 5: Reconstructing a Missing Blob from the Working Tree

If a commit or tree points to a missing/corrupt blob `<oid>`, and you still have that file on disk in your working directory (or in an editor backup), verify its hash and write it back into `.git/objects/`:

```bash
# Check what hash the working-tree file produces
git hash-object path/to/file

# If it matches <missing-oid>, write it directly into the object database
git hash-object -w path/to/file
git fsck --full
```

## Procedure 6: Salvaging Work When History Cannot Be Repaired

If a repository suffered severe disk corruption with unrecoverable missing commits in the middle of history and no remote/peer backup exists:

1. Copy your current working tree (excluding `.git/`) to a clean directory.
2. Re-initialize a fresh repository from the last intact remote clone, or run `git init` if no remote exists, and commit the salvaged working-tree files cleanly.
3. Keep the `.backup` tarball archived offline in case partial blobs from `.git/lost-found/other/` are needed later.
