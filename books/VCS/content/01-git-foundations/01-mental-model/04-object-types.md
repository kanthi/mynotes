---
title: Object Types
---

# Object Types

Git's entire object database (`.git/objects/`) consists of four immutable object types: **blob**, **tree**, **commit**, and **tag**. Every object shares the same on-disk framing—`<type> <byte-size>\0<payload>` compressed with zlib—and is addressed by the cryptographic hash of that exact byte stream.

## Summary of the Four Object Types

| Type | Stores | References Other Objects? | Typical Role |
| :--- | :--- | :--- | :--- |
| `blob` | Raw file bytes | No | File content snapshot (no filename, no permissions) |
| `tree` | Sorted directory entries | Yes (`blob`, `tree`, `commit` for submodules) | Directory listing with mode, name, and hash |
| `commit` | Root `tree`, `parent`s, author, committer, message, optional signature | Yes (`tree` and parent `commit`s) | Point-in-time snapshot in the DAG |
| `tag` | Target object, target type, tag name, tagger, message, optional signature | Yes (usually `commit`) | Signed or annotated release marker |

### 1. Blob (`blob`)

A `blob` stores pure file bytes with no filename, timestamp, or permission bits. Two files in different directories—or different commits—with identical content map to the exact same blob hash.

### 2. Tree (`tree`)

A `tree` models a single directory. Each entry contains:

- **Mode:** Git restricts modes to a small canonical set: `100644` (regular file), `100755` (executable), `120000` (symlink), `040000` (subdirectory tree), and `160000` (gitlink / submodule commit).
- **Object type:** `blob`, `tree`, or `commit`.
- **Object ID:** Raw binary hash (20 bytes for SHA-1, 32 bytes for SHA-256).
- **Filename:** Entry name relative to this directory.

Because Git only tracks the executable bit (`100644` vs. `100755`), fine-grained POSIX permissions (`0600`, `0640`), ACLs, and file ownership are not preserved.

### 3. Commit (`commit`)

A `commit` binds a root `tree` to its history and metadata:

```text
tree 92b8b694...
parent 3b18e512...
author Ada Lovelace <ada@example.org> 1767225600 +0000
committer Ada Lovelace <ada@example.org> 1767225600 +0000
gpgsig -----BEGIN SSH SIGNATURE-----
 ...
 -----END SSH SIGNATURE-----

Add initial parser
```

Notice the distinction between `author` (who originally wrote the change and when) and `committer` (who created this commit object—which changes during `rebase`, `cherry-pick`, or `commit --amend`). In 2025–2026 production workflows, `gpgsig` commonly holds an SSH signature (`gpg.format = ssh`) or Sigstore/GPG signature verified by `git log --show-signature`.

### 4. Annotated Tag (`tag`)

While a lightweight tag is just a reference pointing directly to a commit, an **annotated tag** is a full object in `.git/objects/` with its own tagger, timestamp, message, and optional cryptographic signature.

## Building Objects with Plumbing Commands

You can construct a valid commit in an empty repository without running `git add` or `git commit`:

```bash
mkdir -p /tmp/plumbing-demo && cd /tmp/plumbing-demo
git init -b main

# 1. Write a blob directly to the object store
BLOB_OID=$(printf 'hello plumbing\n' | git hash-object -w --stdin)

# 2. Build a tree containing that blob
TREE_OID=$(printf '100644 blob %s\thello.txt\n' "$BLOB_OID" | git mktree)

# 3. Create a root commit pointing to the tree
COMMIT_OID=$(printf 'initial plumbing commit\n' | git commit-tree "$TREE_OID")

# 4. Point refs/heads/main at the new commit
git update-ref refs/heads/main "$COMMIT_OID"

# Inspect the commit and tree objects
git cat-file -p "$COMMIT_OID"
git cat-file -p "$TREE_OID"
```

```text
tree 8f9c2d...
author User <user@example.com> 1767225600 +0000
committer User <user@example.com> 1767225600 +0000

initial plumbing commit
100644 blob 3b18e5...    hello.txt
```

## Loose Objects vs. Packfiles

Newly created objects start as **loose objects** under `.git/objects/XX/YYYY...` (the first two hex characters form a fan-out directory). During `git gc`, `git repack`, or network transfer, Git bundles objects into **packfiles** (`.git/objects/pack/pack-*.pack`) paired with:

- `.idx` — binary index mapping object IDs to byte offsets in the `.pack` file.
- `.rev` — reverse index mapping pack offsets back to object IDs (accelerating `git cat-file --batch-check` and disk-usage queries).
- `.bitmap` — reachability bitmaps for fast server-side clone and fetch negotiation.

## Failure Modes

> [!WARNING]
> **Failure mode — Dangling objects after `git add`:** Every `git add` writes a blob immediately. If you stage a file containing a secret or large binary and then run `git restore --staged` without committing, the blob remains in `.git/objects/` as an unreferenced (dangling) object until `git gc` prunes it (default `gc.pruneExpire` is 2 weeks).

> [!CAUTION]
> **Failure mode — Object corruption:** If a disk fault or interrupted write corrupts a loose object or packfile, `git fsck --full` detects the hash mismatch immediately. Never manually edit files inside `.git/objects/`; recover missing objects from a healthy remote or backup clone.

Next, see how human-readable names point into this object store in [References: Branches, Tags, and HEAD](05-references.md).
