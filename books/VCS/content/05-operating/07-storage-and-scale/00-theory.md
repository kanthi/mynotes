---
title: Theory
---

# Theory: Git Storage is Packs Plus a Database of Metadata

A production Git platform is never just a directory of bare repositories on disk. It is a split architecture pairing an **append-mostly content-addressed object store** (packfiles and auxiliary indexes) with an **OLTP metadata database** (PostgreSQL, MySQL, or SQLite) that tracks everything outside the Git DAG.

## The Git Storage Layer: Objects, Packs, and Indexes

A bare Git repository on a server stores history across four interacting subsystems:

| Component | On-Disk Files | Primary Role | Scaling Bottleneck |
| :--- | :--- | :--- | :--- |
| **Loose Objects** | `objects/xx/yyyy...` | Newly pushed or unpacked objects before repacking | Inode exhaustion and `stat()` latency on directories |
| **Packfiles & Indexes** | `objects/pack/pack-*.pack`, `.idx`, `.rev` | Zlib-compressed objects with delta compression; `.idx` maps OID to offset; `.rev` maps offset to OID | `mmap()` working-set size and CPU during `git-pack-objects` |
| **Reachability Bitmaps** | `objects/pack/pack-*.bitmap` | Precomputed bitsets of reachable objects per selected commit | `git upload-pack` clone/fetch CPU without bitmaps |
| **Commit-Graph** | `objects/info/commit-graph` (or `commit-graphs/`) | Binary cache of commit parents, timestamps, generation numbers, and changed-path Bloom filters | `O(N)` commit-history walks (`git log`, `merge-base`) |

When a client runs `git clone` or `git fetch`, the server runs `git-upload-pack`. Without a `.bitmap` file and a `commit-graph`, `git-upload-pack` must decompress and walk commit and tree objects on the fly to compute which objects the client needs. With bitmaps and a commit-graph containing changed-path Bloom filters, the server answers reachability queries with bitwise operations and binary lookups in milliseconds.

## Reference Storage: `packed-refs` vs. `reftable`

Every branch, tag, and pull-request ref (`refs/pull/1234/head`) is a pointer to an object ID. Historically, Git stored refs in two places:

- **Loose refs**: individual files under `refs/heads/*`, `refs/tags/*`.
- **`packed-refs`**: a single sorted text file rewritten in full whenever a packed ref is deleted or `git pack-refs` runs.

At 100,000+ refs (common in monorepos with thousands of tags and CI/PR refs), rewriting `packed-refs` becomes an `O(N)` I/O bottleneck and creates lock contention on `.git/packed-refs.lock`.

Git 2.45 introduced production support for the **`reftable`** backend (`git init --ref-format=reftable` or `git refs migrate --ref-format=reftable`):

- Stores refs and reflogs in immutable, prefix-compressed binary blocks (`reftable/`).
- Performs atomic updates by writing small delta tables instead of rewriting the entire ref database.
- Supports fast prefix scans (for example, listing `refs/heads/` without scanning `refs/tags/`).

> [!NOTE]
> Even with `reftable`, servers should still hide internal or high-churn refs from client advertisements using `transfer.hideRefs` (for example, `refs/pull/`, `refs/environments/`, `refs/keep-around/`) so `git ls-remote` and fetch negotiation stay small.

## The Forge Metadata Database

A forge's relational database (typically PostgreSQL) holds all mutable operational state that does not belong in the immutable Git DAG:

- **Identity & Authorization**: Users, teams, SSH public keys, OAuth/OIDC tokens, and repository RBAC policies.
- **Collaboration State**: Issues, pull/merge requests, inline diff comments, review approvals, and branch-protection rules.
- **Pointers & Routing**: Repository disk/shard locations, Git LFS object-to-OID mappings, webhook delivery queues, and CI pipeline status.

## Why Both Layers Must Scale Together

Scaling a Git platform fails when teams optimize only one half of the pair:

- **Fast storage + slow database**: `git fetch` completes in 200 ms, but pre-receive authorization hooks time out waiting on database locks or unindexed permission queries.
- **Fast database + unmaintained packs**: The web UI loads instantly, while `git-upload-pack` saturates 100% CPU repacking thousands of unindexed loose objects and stale delta chains.

Effective capacity planning treats Git pack maintenance (`git maintenance` / `git repack` / `commit-graph` / `reftable` compaction) with the same rigor as PostgreSQL vacuuming and index tuning.
