---
title: Theory
---

# Theory: Content Addressing is the Whole Trick

Every operation in Git—branching, merging, diffing, cloning, and even rebasing—is a consequence of a single architectural choice: Git is a **content-addressed, immutable Merkle Directed Acyclic Graph (DAG)** of full directory snapshots, with mutable pointers layered on top.

## Content-Addressed Storage

In a traditional filesystem, you look up data by *location* (path on disk); if you overwrite `/etc/hosts`, the previous contents are gone. In Git's object database (`.git/objects/`), you look up data by the **cryptographic hash of its contents**:

```text
Object ID (OID) = Hash( "<type> <byte-length>\0" + <raw-payload> )
```

Two properties follow immediately from this formula:

1. **Deduplication is automatic.** Storing the same 50 MB file in 400 commits or under 10 different filenames produces the exact same hash and writes the object once.
2. **Objects are immutable.** Changing a single byte of a file produces a completely different hash, which creates a new object rather than modifying the existing one. Integrity verification (`git fsck`) is simply recomputing the hash of every object and comparing it to its filename.

## Snapshots, Not Deltas

Older version control systems (CVS, Subversion) store a base file and a chain of forward or reverse line-by-line diffs. Checking out revision 500 requires applying 499 patches.

At the logical layer, **Git stores complete snapshots**. Every commit points to a root `tree` object representing the entire repository directory structure at that instant. If a file did not change between Commit A and Commit B, Commit B's tree simply points to the *same existing blob hash* as Commit A's tree.

```text
Commit C1 ──► Tree T1 ──► README.md (blob b1)
                      └── src/ (Tree T2) ──► main.rs (blob b2)

Commit C2 (parent: C1, only main.rs edited)
          ──► Tree T3 ──► README.md (blob b1)   <-- reused, zero bytes copied
                      └── src/ (Tree T4) ──► main.rs (blob b3)
```

Because `Tree T3` points directly to `blob b1`, checking out `C2` or diffing `C1` against `C2` never replays history from the root commit. Diffing `C1` and `C2` walks the two trees in lockstep and immediately skips any subtree or blob whose hash matches on both sides.

> [!NOTE]
> Delta compression *does* exist in Git, but strictly as an invisible physical storage optimization inside packfiles (`.pack`), never in the logical commit model.

## The Four Object Types

Git's entire object store contains only four object types:

| Type | Contains | References |
| :--- | :--- | :--- |
| `blob` | Raw file bytes (no filename, no permissions) | None (leaf node) |
| `tree` | Sorted directory entries: mode, type, OID, name | `blob`s and child `tree`s |
| `commit` | Root tree OID, parent commit OIDs, author, committer, message | One `tree`, zero or more parent `commit`s |
| `tag` | Target OID, target type, tag name, tagger, message, optional signature | Usually one `commit` (annotated tag) |

Because a `tree` hash depends on the hashes of all its child `tree`s and `blob`s, and a `commit` hash depends on its `tree` hash and all its `parent` commit hashes, **every commit ID cryptographically seals the entire history of the repository up to that point**. You cannot alter an ancestor commit or a single byte in a historical file without changing every descendant commit hash.

## Mutable Refs Over an Immutable Graph

If objects cannot be changed, how do `git commit --amend` or `git rebase` "rewrite history"?

They do not mutate existing objects. Instead, Git:

1. Creates brand-new `blob`, `tree`, and `commit` objects in `.git/objects/`.
2. Updates a **reference** (a small file or database entry like `refs/heads/main`) to point to the new commit OID.

```text
Before amend:
  C1 ◄── C2  (main)

After amend:
  C1 ◄── C2  (unreachable, retained in reflog until GC)
   ▲
   └──── C2' (main)
```

Because `C2` is immutable, `git reflog` can always jump back to `C2` until garbage collection (`git gc`) prunes unreachable objects after the reflog expiration window (90 days by default for reachable reflog entries, 30 days for unreachable ones).

## Failure Modes of the Model

- **Large binary assets**: Because content addressing treats every modified byte sequence as a new `blob`, modifying a 500 MB binary file across 20 commits stores 20 distinct blobs (and packfile deltas rarely compress encrypted or already-compressed binaries like `.zip`, `.png`, or model weights). Use Git LFS for large mutable binaries.
- **Secret leaks**: Removing a password with a new commit (`git rm`) leaves the original `blob` and `commit` intact in the DAG. Scrubbing a secret requires rewriting every descendant commit (`git filter-repo`) and force-pushing, because the old commit hashes remain valid as long as any ref or clone retains them.
- **Filename encoding and permissions**: A `blob` stores no metadata; file mode (`100644` vs `100755`) and filenames live in the parent `tree`. Changing only a file's executable bit creates a new `tree` object while reusing the exact same `blob` OID.
