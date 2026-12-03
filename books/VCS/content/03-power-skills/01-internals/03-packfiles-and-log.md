---
title: Packfiles and git log
---

# Packfiles and git log

Running `git log` on a repository with 500,000 commits and 100,000 files touches two completely different performance regimes depending on whether Git has precomputed acceleration indexes. Without them, `git log` decompresses thousands of packfile objects on the fly; with them, `git log` answers graph queries in milliseconds.

## Why `git log` Can Be Slow

Every commit object lives inside a packfile alongside blobs and trees. By default, a naive `git log --graph`, `git merge-base`, or `git log A..B` must:

1. Locate each commit OID in the `.idx` file.
2. Decompress the commit object from `.pack` to read its `parent` OIDs, `tree` OID, and timestamp.
3. Repeat for every reachable ancestor until the walk terminates.

Path-filtered queries (`git log -- src/auth.go`) are even more expensive: for every commit in the walk, Git must also decompress the commit's `tree` and its parent's `tree` to check whether `src/auth.go` changed.

## The Commit-Graph File

To avoid decompressing commit objects during history walks, Git stores a compact binary index in `.git/objects/info/commit-graph` (or incremental layers under `.git/objects/info/commit-graphs/commit-graph-chain`).

Each fixed-width record in the commit-graph contains:
- The commit OID (sorted for binary search).
- Integer indices of its parent commits (no hash lookups required during traversal).
- Its root `tree` OID.
- Its commit timestamp and **topological generation number**.

### Generation Numbers and Graph Pruning

When computing `git merge-base A B` or `git log --topo-order`, Git needs to know when one commit cannot possibly be an ancestor of another. Commit timestamps are unreliable because developer clocks can skew backward.

Instead, the commit-graph assigns every commit a **generation number**:
- **Generation v1 (topological level)**: Root commits have level `1`; every other commit has `max(parent levels) + 1`.
- **Generation v2 (corrected commit date, default in modern Git)**: `max(commit_time, max(parent corrected_dates) + 1)`.

If commit `X` has a lower generation number than commit `Y`, `X` **cannot** be a descendant of `Y`, allowing Git to prune entire subgraphs immediately without decompressing a single packfile object.

### Changed-Path Bloom Filters

When you build the commit-graph with `--changed-paths`:

```bash
git commit-graph write --reachable --changed-paths
```

Git computes a **Bloom filter** (a compact probabilistic bitset) of all file and directory paths modified between each commit and its first parent. During `git log -- path/to/file.rs`:

1. Git hashes `path/to/file.rs` against each commit's Bloom filter in the commit-graph.
2. If the Bloom filter returns **definitely not modified** (~98% of commits), Git skips decompressing both trees entirely.
3. Only when the Bloom filter returns **maybe modified** does Git open the packfile and compare the trees.

```bash
# Verify commit-graph integrity and check whether Bloom filters are present
git commit-graph verify

# Trace commit-graph and Bloom filter usage on a path history query
GIT_TRACE2_PERF=1 git log -n 5 --oneline -- README.md
```

## Reachability Bitmaps

Commands like `git log --objects`, `git rev-list --objects --all`, and server-side `git clone` / `git fetch` must enumerate not just commits, but every `tree` and `blob` reachable from them. Walking millions of trees on every request is CPU-bound.

A **reachability bitmap** (`.bitmap` file paired with a `.pack` or `multi-pack-index`) precomputes an EWAH-compressed bitset for selected commits across history. Each bit corresponds to an object position in the packfile:

- `1` = object is reachable from that commit.
- `0` = object is not reachable.

Computing `git rev-list --objects B ^A` reduces from a full tree-and-blob traversal to a bitwise `(bitmap(B) AND NOT bitmap(A))` operation.

Generate both a multi-pack index and reachability bitmap locally with:

```bash
git multi-pack-index write --bitmap
```

> [!TIP]
> Enable automatic commit-graph updates on `git fetch` and `git gc` so your acceleration indexes never go stale:
> `git config --global fetch.writeCommitGraph true`
> `git config --global gc.writeCommitGraph true`

## Failure Modes and Pitfalls

- **Stale commit-graph after fetches or rebases**: If `fetch.writeCommitGraph` is disabled and `git maintenance` is not running, newly fetched commits fall back to slow packfile decompression while older commits use the graph. Run `git commit-graph write --reachable --changed-paths --split` (or `git maintenance run --task=commit-graph`) to update incrementally.
- **Shallow clones and commit-graphs**: Repositories cloned with `--depth=N` contain grafted commits whose parents are missing locally. Verify whether `git commit-graph` skips or warns on shallow boundaries before relying on Bloom-filtered `git log` in CI.
- **Missing bitmaps after repacking**: Running `git repack -ad` without `-b` (or `--write-bitmap-index`) deletes the existing `.bitmap` file, causing sudden CPU spikes on `git rev-list --objects` until bitmaps are regenerated.
