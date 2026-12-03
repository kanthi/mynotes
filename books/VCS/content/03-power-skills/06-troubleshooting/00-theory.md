---
title: Theory
---

# Theory: fsck Walks the Graph; Repair is Restore Reachability

A Git repository is not a black box of binary files; it is a content-addressed directed acyclic graph (DAG) backed by an object store, a set of mutable named references, and a staging index. Understanding how those three layers relate turns repository corruption from guesswork into deterministic diagnosis.

## The Three Layers of Repository Integrity

Every Git repository consists of three distinct persistence layers:

1. **Object Database (`.git/objects/`):** Immutable, zlib-compressed objects (blobs, trees, commits, and tags) stored either as loose files (`.git/objects/xx/yyyy...`) or packed into delta-compressed packfiles (`.git/objects/pack/*.pack` with `.idx` indexes). Each object's identifier is the cryptographic hash (SHA-1 or SHA-256) of its `<type> <size>\0<payload>` byte stream.
2. **References (`.git/refs/`, `packed-refs`, or `reftable/`, plus `HEAD`):** Mutable pointers mapping human-readable names (`refs/heads/main`, `refs/tags/v1.0.0`) to object IDs, or symbolic pointers (`HEAD -> refs/heads/main`).
3. **Working State (`.git/index` and `.git/logs/`):** The binary staging index linking working-tree paths to blob OIDs, and append-only reflogs recording previous ref positions.

Because objects are immutable and content-addressed, corruption behaves differently at each layer. A torn write to `.git/index` or a zeroed-out branch ref file breaks *navigation*, while all underlying commits and blobs remain intact in `.git/objects/`. Conversely, a truncated loose object or bit-rotted packfile breaks *content integrity* and cannot be reconstructed from thin air without an external copy.

## What `git fsck` Actually Verifies

`git fsck` (file system check) performs two orthogonal verification passes:

1. **Structural and Hash Integrity:** Every loose object and packfile entry is decompressed, parsed, and re-hashed. If the computed hash does not match the filename or pack index entry, or if a tree object has unsorted entries or invalid file modes, `fsck` flags it as `corrupt` or `error`.
2. **Graph Reachability:** Starting from root pointers—all refs under `refs/`, `HEAD`, `.git/index`, and optionally reflogs—`fsck` walks every parent pointer on commits, every tree pointer on commits, and every subtree/blob pointer on trees.

The walk classifies graph anomalies into four categories:

| `fsck` Finding | Meaning | Severity |
| :--- | :--- | :--- |
| `dangling commit/tree/blob` | Valid object exists in `.git/objects/`, but no ref, index, or `HEAD` points to it | Normal (leftover from `rebase`, `amend`, or `reset`) |
| `unreachable` (with `--unreachable`) | Valid object not reachable from roots, even if referenced by another unreachable object | Normal until `git gc` prunes it |
| `missing <type> <oid>` | A reachable commit or tree points to an object ID that does not exist locally | **Critical** (incomplete clone, failed transfer, or deleted object) |
| `corrupt` / `sha1 mismatch` | Stored bytes fail decompression, header parsing, or hash verification | **Critical** (disk corruption, interrupted write, or hardware fault) |

> [!NOTE]
> Dangling objects are not corruption. Every `git commit --amend` or `git rebase` leaves the previous commit object dangling in `.git/objects/` until `git gc` expires its reflog entry and prunes it.

## Why Repair Means Restoring Reachability

In practice, more than 80% of local repository failures stem from broken pointers rather than destroyed objects:

- An interrupted checkout or power loss leaves `.git/index` truncated (`fatal: index file smaller than expected`). Removing `.git/index` and running `git reset` rebuilds the index directly from `HEAD`'s tree.
- A deleted branch or `git reset --hard` removes a ref pointer, not the commit objects. Repairing it means locating the commit OID in `git reflog` or `git fsck --lost-found` and updating the ref with `git branch` or `git update-ref`.
- A corrupted `HEAD` file (`fatal: bad object HEAD`) breaks symbolic resolution; pointing `HEAD` back to a valid branch with `git symbolic-ref HEAD refs/heads/main` restores the root pointer immediately.

## The Boundary of Local Repair

Content-addressing imposes a hard mathematical limit on local repair: **Git cannot regenerate missing or corrupt object bytes from their hash alone.** Because SHA-1 and SHA-256 are one-way functions, knowing that tree `a3f9...` expects blob `9c12...` tells you *what* is missing, not *what bytes were inside it*.

When `git fsck` reports `missing` or `corrupt` objects, recovery requires sourcing the intact object from outside the damaged object store:

- **Remote or peer clones:** Fetching or copying the missing loose object or packfile from `origin` or a teammate's clone restores the exact byte-for-byte object because the hash guarantees identity.
- **Unpacking intact packfiles:** If a `.idx` file is corrupt while `.pack` is intact, `git index-pack` regenerates the index. If a packfile has a damaged region, `git unpack-objects -r` extracts every undamaged object it can read before failing.
- **Working tree fallback:** If an uncommitted or recently committed blob is corrupt in `.git/objects/` but still exists on disk in the working tree, `git hash-object -w <file>` recomputes the exact same OID and writes a valid object back into the store.

## Preventative Verification at Transfer Boundaries

Modern Git (2.x+) enforces object validation during network transfers so one corrupt client cannot poison a central server. Enabling `transfer.fsckObjects = true` (or `receive.fsckObjects` and `fetch.fsckObjects` independently) instructs Git to run `fsck` checks on every incoming packfile before updating refs, rejecting malformed trees, invalid dates, or broken links before they enter the repository graph.
