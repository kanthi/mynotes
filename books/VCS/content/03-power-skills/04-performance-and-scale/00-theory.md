---
title: Theory
---

# Theory: Scale is Reachability and Pack Shape

Git performance degrades along two distinct axes: **graph traversal cost** (walking commits, trees, and refs to compute reachability) and **object storage shape** (how packfiles, deltas, and bitmaps are laid out on disk and streamed over the wire). Optimizing one without understanding the other leaves bottlenecks intact.

## The Four Scaling Bottlenecks

Every slow Git operation maps to one or more of four underlying costs:

| Bottleneck | Affected Operations | Primary Mitigation |
| :--- | :--- | :--- |
| Working-tree `lstat()` scan | `git status`, `git diff`, `git add` | `fsmonitor`, `untrackedCache`, sparse-checkout cone mode |
| Commit DAG traversal | `git log`, `git merge-base`, `git rev-list` | Serialized `commit-graph` with generation numbers |
| Packfile & delta lookup | `git blame`, `git show`, `git clone`, `git fetch` | Multi-pack-index (MIDX), reachability bitmaps, geometric repacking |
| Reference enumeration | `git fetch`, `git push`, `git show-ref` | Packed refs, `reftable` backend (Git 2.45+), ref-prefix negotiation |

## Reachability and the Commit-Graph

By default, computing `git log --graph` or `git merge-base A B` requires decompressing commit objects from packfiles, parsing their parent pointers, and walking the DAG in memory. On a repository with 500,000 commits, parsing individual commit objects takes seconds per query.

Git solves this with `.git/objects/info/commit-graph` (or a split chain under `commit-graphs/`). The commit-graph file stores commit OIDs, parent indices, root tree OIDs, and **topological generation numbers** in a flat, memory-mapped binary table:

- **Generation numbers (v2, corrected commit-date)**: If commit $A$ has a strictly lower generation number than commit $B$, $A$ cannot possibly be an ancestor of $B$. Reachability queries (`git merge-base`, `git branch --contains`, `git log --topo-order`) prune entire subgraphs in $O(1)$ integer comparisons without decompressing a single object.
- **Changed-path Bloom filters**: When `git commit-graph write --reachable --changed-paths` is enabled, Git stores a small Bloom filter per commit recording which directory/file paths changed. `git log -- path/to/file` skips commits whose Bloom filter proves the path was untouched, accelerating path-filtered history by an order of magnitude.

## Packfile Shape, Deltas, and MIDX

Git stores objects either **loose** (one zlib-compressed file per object in `.git/objects/xx/`) or **packed** (concatenated, delta-compressed streams in `.pack` files paired with `.idx` binary search tables).

### Why Pack Shape Matters

1. **Loose object proliferation**: Thousands of loose objects saturate filesystem directory caches and defeat delta compression.
2. **Packfile fragmentation**: Frequent `git fetch` and `git push` operations create many small `.pack` files. Looking up an OID across $P$ packs requires $P$ binary searches unless indexed together.
3. **Delta chain depth**: Git stores modified blobs as deltas against a base object. Deep delta chains (`--depth=50`+) shrink disk size at the cost of CPU decompression work on every read.
4. **Pack order and locality**: Objects in a packfile are sorted by type and recency (commits, trees, blobs). Good locality ensures a single `git log` or `git clone` reads sequential disk pages rather than seeking randomly.

### Multi-Pack-Index (MIDX) and Reachability Bitmaps

A **Multi-Pack-Index** (`multi-pack-index`) merges the object lookup tables of all packfiles in `.git/objects/pack/` into a single sorted index. Lookups drop from $O(P \log N_i)$ to $O(\log N_{\text{total}})$, and Git can safely deduplicate objects across packs during geometric repacking.

**Reachability bitmaps** (`.bitmap` files attached to a pack or MIDX) precompute the transitive closure of objects reachable from selected commits (branch tips and tags) as compressed EWAH bitsets. During `git clone` or `git fetch`, the server computes `want ^have` via bitwise `AND NOT` over bitmaps in milliseconds instead of walking millions of trees and blobs.

> [!IMPORTANT]
> Reachability bitmaps require packfile closure: every object referenced by a bitmapped commit must exist inside the bitmapped pack (or the set of packs covered by the MIDX). Partial or shallow server configurations that break pack closure disable bitmap generation.

## Wire Protocol v2 and Negotiation

In older Git versions, `git fetch` opened by having the server advertise *every* ref in the repository—tens of thousands of tags and pull-request refs—before the client even stated what it wanted.

Git **protocol v2** (`protocol.version=2`, default in modern Git) reverses this:
- The client sends `ls-refs` with explicit ref prefixes (`refs/heads/main`, `refs/tags/v2.*`), eliminating multi-megabyte ref advertisements.
- Negotiation uses **fetch-pack** skipping and `wait-for-done`, allowing clients with deep histories to converge on common ancestors in fewer round trips.
- Partial clones (`--filter=blob:none` or `--filter=tree:0`) instruct the server to omit filtered objects from the packfile and serve them lazily on demand.

Related chapters: [Large Repositories](01-large-repositories.md), [Shallow, Partial, and Sparse Clones](02-shallow-sparse-partial.md), [Performance Tuning](03-performance-tuning.md), and [Git Maintenance](04-git-maintenance.md).
