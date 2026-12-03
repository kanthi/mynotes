---
title: Performance Tuning
---

# Performance Tuning

Systematic Git performance tuning starts with profiling where time is spent, then enabling the specific caching, indexing, and filesystem hooks that eliminate that bottleneck. Guessing configuration flags without measuring often adds complexity without improving latency.

## Profiling Slow Commands with `GIT_TRACE2_PERF`

Before changing any configuration, capture a Trace2 performance log for the slow command:

```bash
# Print hierarchical timing breakdown to stderr
GIT_TRACE2_PERF=1 git status

# Or write structured JSON telemetry to a file for analysis
GIT_TRACE2_PERF=/tmp/git-perf.log git fetch origin
```

Look at the `region_enter` / `region_leave` and `elapsed` columns in the Trace2 output:
- Time dominated by **`read_index` / `refresh_index` / `preload_index`**: Working-tree `lstat()` overhead -> enable `fsmonitor` and `untrackedCache`.
- Time dominated by **`revision_walk` / `commit_graph`**: Graph traversal overhead -> rebuild `commit-graph` with `--changed-paths`.
- Time dominated by **`pack-objects` / `index-pack`**: Packfile fragmentation or missing bitmaps -> run `git repack` with MIDX and bitmaps.
- Time dominated by **`ls-refs` / `fetch-pack` / `ssh`**: Network round trips or ref advertisement -> verify `protocol.version=2` and prune stale refs.

## Working-Tree Acceleration

On repositories with tens of thousands of files, `git status` spends most of its time calling `lstat()` on every tracked path and scanning directories for untracked files.

### Built-In Filesystem Monitor (`core.fsmonitor`)

Since Git 2.37, Git includes a built-in cross-platform daemon (`git fsmonitor--daemon`) that watches the working tree via OS file-system events (inotify on Linux, FSEvents on macOS, ReadDirectoryChangesW on Windows) and answers `git status` with only the paths modified since the last check:

```bash
# Enable the built-in fsmonitor daemon for the current repository
git config core.fsmonitor true

# Enable untracked cache (stores directory mtimes in .git/index)
git config core.untrackedCache true

# Verify fsmonitor is running
git fsmonitor--daemon status
```

To test whether your filesystem supports `core.untrackedCache` (required on some network filesystems):

```bash
git update-index --test-untracked-cache
```

### Index Format v4 and Parallel Preload

Index format v4 compresses path prefixes in `.git/index`, shrinking the index file by 30–50% on deep directory trees and speeding up index reads:

```bash
# Upgrade .git/index to version 4
git update-index --index-version=4
git config index.version 4

# Parallelize index lstat() checks across CPU cores (0 = auto-detect)
git config preload.index true
git config index.threads 0
```

### `feature.manyFiles` Bundle

Git provides a single meta-setting that enables `index.version=4`, `core.untrackedCache=true`, and `index.skipHash=true` (skipping the SHA-1/SHA-256 trailing checksum write on `.git/index` updates):

```bash
git config feature.manyFiles true
```

## Graph and Packfile Acceleration

### Commit-Graph and Changed-Path Bloom Filters

Generate or refresh the commit-graph with generation numbers and changed-path Bloom filters:

```bash
# Ensure Git reads and writes commit-graph files automatically
git config core.commitGraph true
git config fetch.writeCommitGraph true

# Build the graph with changed-path Bloom filters now
git commit-graph write --reachable --changed-paths --split
```

Verify the commit-graph is active and inspect its chunks:

```bash
git commit-graph verify
```

### Multi-Pack-Index (MIDX) and Geometric Repacking

Instead of running expensive full `git gc --aggressive` passes that rewrite gigabytes of packfiles unnecessarily, use geometric repacking (`--geometric=2`) combined with a Multi-Pack-Index:

```bash
# Enable MIDX and bitmap usage
git config core.multiPackIndex true
git config pack.useBitmaps true

# Geometrically merge small packs without touching the huge base pack
git repack --geometric=2 -d --write-midx --write-bitmap-index
```

With `--geometric=2`, Git ensures each packfile is at least twice the size of the next smaller packfile. Small incremental fetch packs are merged quickly, while multi-gigabyte base packs remain untouched until smaller packs accumulate enough mass.

## Network and Transport Tuning

Ensure Git uses protocol v2, parallel submodule fetches, and negotiated pack transfers:

```bash
# Protocol v2 (default in modern Git, explicit for older environments)
git config --global protocol.version 2

# Parallelize submodule fetches and object checkouts
git config --global submodule.fetchJobs 8
git config --global checkout.workers 0
git config --global fetch.parallel 8
```

For SSH remotes, enabling `ControlMaster` in `~/.ssh/config` eliminates TLS/SSH handshake latency across repeated `git fetch` and `git push` invocations:

```text
Host github.com
  ControlMaster auto
  ControlPath ~/.ssh/cm-%r@%h:%p
  ControlPersist 10m
```

## Baseline Tuning Profile

For a large active development repository, apply this minimal, high-impact configuration:

```bash
git config feature.manyFiles true
git config core.fsmonitor true
git config core.commitGraph true
git config core.multiPackIndex true
git config fetch.writeCommitGraph true
git config checkout.workers 0
git maintenance start
```

> [!TIP]
> Running `git maintenance start` schedules background prefetching, `commit-graph` updates, and incremental repacking automatically so repository performance does not degrade over months of commits.

Related chapters: [Theory: Scale is Reachability and Pack Shape](00-theory.md), [Large Repositories](01-large-repositories.md), [Shallow, Partial, and Sparse Clones](02-shallow-sparse-partial.md), and [Git Maintenance](04-git-maintenance.md).
