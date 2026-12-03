---
title: Theory
---

# Theory: Snapshots, Names, and a Graph

Git is a content-addressed filesystem layered beneath a directed acyclic graph of snapshots and a mutable table of human-readable names. Every higher-level command—`commit`, `branch`, `merge`, `rebase`, `cherry-pick`, `bisect`—reduces to creating immutable objects, linking them into a graph, or updating a pointer to an object ID.

## Snapshots Instead of Patch Chains

Early version control systems stored an initial file and a sequence of forward or reverse line-by-line diffs (deltas). Reconstructing revision $N$ required applying $N$ patches in order, making branch switching and historical comparisons $O(N)$ in history depth.

Git stores **snapshots of the entire directory tree** at each commit:

- Each file version is stored once as an immutable **blob** keyed by the cryptographic hash of its header and content.
- Each directory is stored as an immutable **tree** mapping filenames and file modes to blob and subtree hashes.
- Each **commit** records a single root tree hash, zero or more parent commit hashes, author/committer metadata, and a message.

If a repository has 10,000 files and a commit modifies two of them, Git writes two new blobs, the affected parent trees along the path to the root, and one commit object. Unchanged files and subdirectories reuse their existing object hashes by reference.

> [!NOTE]
> Git still compresses objects on disk using zlib and, during garbage collection or network transfer, computes **packfile deltas** between similar objects. Delta compression is strictly a storage and transport optimization; the logical data model remains a full snapshot per commit.

## Content Addressing and Immutability

Every object in `.git/objects/` is addressed by the digest of its type, byte length, a null byte, and its payload:

```text
object_id = Hash( "<type> <size>\0<raw_bytes>" )
```

Historically Git used SHA-1 (160-bit, 40 hex characters). Modern Git (2.29+ experimental, 2.45+ production-ready across major forges and tooling) supports **SHA-256** (`--object-format=sha256`, 64 hex characters) to eliminate chosen-prefix collision risks:

```bash
git init --object-format=sha256 /tmp/demo-sha256
cd /tmp/demo-sha256
printf 'hello content addressing\n' | git hash-object -w --stdin
```

```text
3a8f... (64-character SHA-256 object ID)
```

Because the object ID is derived from the content itself:

1. **Deduplication is automatic.** Identical files across branches, directories, or unrelated commits share a single blob.
2. **Integrity is self-verifying.** Any bit flip in a packfile or loose object fails hash verification during `git fsck` or transfer.
3. **Objects are immutable.** Changing a single byte—or even a commit timestamp or parent hash—produces a completely different object ID. History is never edited in place; operations like `git commit --amend` or `git rebase` construct new commits alongside the old ones.

## Mutable Names Over an Immutable Graph

Raw 40- or 64-character hashes are precise but unusable for daily workflows. Git separates the immutable object store from a lightweight, mutable **reference** layer (`refs/heads/*`, `refs/tags/*`, `HEAD`).

- A **branch** is a 41-byte (or 65-byte) pointer to a single commit ID. Creating a branch does not copy files; it writes one hash.
- Advancing a branch on commit updates that pointer to the new commit whose parent is the previous tip.
- `HEAD` is a symbolic reference that normally points to a branch name (`ref: refs/heads/main`), identifying both the current baseline snapshot and which branch pointer moves on the next commit.

```text
refs/heads/main ──▶ [ C2 ] ──▶ [ C1 ] ──▶ [ C0 ]
                      ▲
                     HEAD
```

## Complexity and Operational Implications

Separating snapshots, graph edges, and mutable names explains Git's performance characteristics and common failure modes:

| Operation | Underlying Mechanism | Complexity |
| :--- | :--- | :--- |
| Create or delete a branch | Write or unlink a ref entry | $O(1)$ |
| Compare two commits (`git diff A B`) | Walk trees, skip identical subtree hashes | $O(\text{changed subtrees})$ |
| Switch branches | Diff target tree vs current tree, update modified files | $O(\text{changed files})$ |
| `git reset --hard <oid>` | Move current branch ref, overwrite index and working tree | $O(\text{changed files})$ |

> [!WARNING]
> **Failure mode — Rewriting shared history:** Because commits are immutable, amending or rebasing commits that have already been pushed creates divergent object IDs for the same logical changes. Teammates holding the old commit graph will face duplicate commits or forced merges unless they reset onto the rewritten branch.

> [!CAUTION]
> **Failure mode — Large uncompressible binaries:** Content addressing deduplicates identical files, but changing 1 byte in a 500 MB binary produces a brand-new 500 MB blob on every commit. Without Git LFS or partial clones (`--filter=blob:none`), every clone downloads every historical revision of that binary.

For deeper inspection of each layer, continue to [The Version Control Landscape](01-version-control-landscape.md), [The Directed Acyclic Graph](02-directed-acyclic-graph.md), [The Three-Tree Model](03-three-tree-model.md), and [Object Types](04-object-types.md).
