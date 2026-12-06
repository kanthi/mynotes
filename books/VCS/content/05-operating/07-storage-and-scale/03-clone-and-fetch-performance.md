---
title: Clone and Fetch Performance
---

# Clone and Fetch Performance

At scale, `git clone` and `git fetch` dominate both network egress and compute spend on a Git forge. A single unoptimized CI/CD thundering herd cloning a 5 GB monorepo across 200 ephemeral runners can saturate 10 Gbps NICs and exhaust CPU/memory on `git-upload-pack` within seconds. Achieving predictable, sub-second incremental fetches and high-throughput clones requires tuning both sides of the Git wire protocol and offloading initial bulk transfers away from dynamic pack generation.

## Wire Protocol v2 and `git-upload-pack` Mechanics

When a client runs `git fetch` or `git clone`, it invokes `git-upload-pack` on the server over SSH or Smart HTTP. Understanding the phases inside `git-upload-pack` explains where CPU, memory, and disk I/O are spent.

1. **Reference Discovery (`ls-refs`)**: Under Wire Protocol v1, the server unconditionally dumped every ref in the repository (`refs/heads/*`, `refs/tags/*`, `refs/pull/*`, `refs/merge-requests/*`) before the client could ask for anything. On repositories with 100,000+ refs, the ref advertisement alone exceeded 10 MB per fetch. Wire Protocol v2 (`protocol.version = 2`, default in modern Git) replaces this with a client-initiated `ls-refs` command using `ref-prefix` filters (for example, `refs/heads/main`).
2. **Object Negotiation (`fetch`)**: The client sends `want <oid>` for target commits and `have <oid>` for commits it already possesses. The server walks the commit graph backward to find the common ancestor boundary. Without a `commit-graph` file, this walk parses compressed commit objects from packfiles on disk.
3. **Counting and Delta Compression (`pack-objects`)**: Once the server knows the exact set of unreachable-by-client objects, `git-pack-objects` enumerates trees and blobs, attempts delta compression, and streams the resulting packfile.

```text
Client                          Server (git-upload-pack)
  |--- capability handshake ------->|
  |<-- v2 capabilities -------------|
  |--- ls-refs (prefix: main) ----->|  (reads packed-refs / reftable)
  |<-- main OID --------------------|
  |--- fetch (want X, have Y) ----->|  (walks commit-graph + reachability bitmaps)
  |<-- packfile stream -------------|  (reuses pack chunks or runs pack-objects)
```

> [!IMPORTANT]
> If your reverse proxy, SSH wrapper, or Git HTTP gateway strips the `Git-Protocol: version=2` header (or `GIT_PROTOCOL` environment variable over SSH), clients silently fall back to Protocol v1 and force full ref-list serialization on every `git fetch`.

## Server-Side Optimizations

### Multi-Pack-Index (MIDX) and Reachability Bitmaps

Without reachability bitmaps, `git-upload-pack` must traverse every commit and tree reachable from `want` (and exclude every object reachable from `have`) on every clone or large fetch. On a repository with 1 million objects, a single clone can consume multiple CPU cores for tens of seconds just enumerating objects.

A **reachability bitmap** precomputes a compressed EWAH bitset for selected commits, recording every object reachable from that commit. Finding the objects needed for a clone becomes a fast bitwise `OR`/`ANDNOT` operation rather than a graph traversal.

In repositories with multiple packfiles, Git historically supported only a single bitmap tied to a single monolithic packfile (`repack -adb`). Modern Git (2.34+ through 2.48+) supports **Multi-Pack-Index (MIDX) bitmaps**, which span all packfiles in the repository without forcing a full repack into one giant `.pack` file:

```bash
# Configure a bare repository for MIDX bitmaps and commit-graphs
git -C /var/git/repos/monorepo.git config core.multiPackIndex true
git -C /var/git/repos/monorepo.git config pack.writeBitmapHashCache true
git -C /var/git/repos/monorepo.git config pack.writeBitmapLookupTable true
git -C /var/git/repos/monorepo.git config core.commitGraph true
git -C /var/git/repos/monorepo.git config gc.writeCommitGraph true

# Generate commit-graph with changed-path Bloom filters, then MIDX + bitmap
git -C /var/git/repos/monorepo.git commit-graph write --reachable --changed-paths
git -C /var/git/repos/monorepo.git multi-pack-index write --bitmap
```

`pack.writeBitmapLookupTable` (introduced in Git 2.38) stores a binary-searchable table of bitmapped commits, avoiding linear scans through thousands of bitmap entries when a client requests an older commit.

### Pack-Objects Cache and Hook Offloading

Even with bitmaps, 200 CI runners executing `git clone --depth=1` at the exact same second will compute the exact same packfile 200 times. You can eliminate duplicate `pack-objects` work using `uploadpack.packObjectsHook`:

```ini
# /etc/gitconfig on the Git server
[uploadpack]
    packObjectsHook = /usr/local/bin/git-pack-objects-cache
```

The hook intercepts `git pack-objects` arguments and `stdin` (`want`/`have` lines), hashes them into a cache key (scoped by repository path and object-set hash), and either streams a cached packfile from NVMe/tmpfs or runs `git pack-objects`, teeing the output to the cache and the client simultaneously.

> [!WARNING]
> Never let `uploadpack.packObjectsHook` point to an untrusted or repository-local path. Because `git-upload-pack` executes it on behalf of remote clients, a misconfigured relative path or writable config allows arbitrary command execution. Always set it in system-level `/etc/gitconfig` with root-owned binaries.

### Offloading Initial Clones with `bundle-uri`

For large repositories, even a cached `git-upload-pack` stream ties up server sockets and compute. **Bundle URIs** (stabilized across Git 2.38–2.48+) let the server advertise pre-built `.bundle` files hosted on a CDN or S3-compatible object store.

1. The server advertises `bundle-uri` during the Protocol v2 handshake.
2. The client downloads the static bundle(s) over HTTPS from the CDN (using parallel/resumable HTTP transfers).
3. The client unbundles the objects locally, then runs a tiny `git fetch` against the Git server for only the commits created *after* the bundle was generated.

```bash
# Server-side: create a daily base bundle and upload to object storage
git -C /var/git/repos/monorepo.git bundle create /tmp/monorepo-base.bundle --all
aws s3 cp /tmp/monorepo-base.bundle s3://git-bundles-prod/monorepo/base.bundle

# Advertise the bundle manifest in the bare repo config
git -C /var/git/repos/monorepo.git config uploadpack.advertiseBundleURIs true
git -C /var/git/repos/monorepo.git config bundle.version 1
git -C /var/git/repos/monorepo.git config bundle.mode any
git -C /var/git/repos/monorepo.git config bundle.base.uri "https://cdn.example.com/bundles/monorepo/base.bundle"
```

Clients opt in with `git -c fetch.bundleURI=true clone` or globally via `git config --global transfer.bundleURI true`.

## Client and CI/CD Optimizations

Server tuning only solves half the equation. CI/CD pipelines and developer workstations routinely download orders of magnitude more data than they read.

| Strategy | Command / Flag | What It Transfers | Best Use Case |
| :--- | :--- | :--- | :--- |
| **Shallow Clone** | `git clone --depth=1 --single-branch` | Tip commit + trees + blobs | Stateless CI builds that never run `git log` or `git blame` |
| **Blobless Partial Clone** | `git clone --filter=blob:none` | All commits + all trees; blobs fetched lazily on checkout | Developer workstations and monorepo CI jobs needing full history |
| **Treeless Partial Clone** | `git clone --filter=tree:0` | Commits only; trees and blobs fetched on demand | Ephemeral CI runners performing single-commit builds or sparse checkouts |
| **Cone-Mode Sparse Checkout** | `git sparse-checkout set --cone services/api` | Materializes only specified directories in the working tree | Monorepos with tens of thousands of files |

Enable partial clone support on the server explicitly:

```bash
git -C /var/git/repos/monorepo.git config uploadpack.allowFilter true
git -C /var/git/repos/monorepo.git config uploadpack.allowAnySHA1InWant true
```

Combine treeless or blobless clones with cone-mode sparse checkout for fast CI jobs:

```bash
git clone --filter=blob:none --no-checkout --sparse https://git.example.com/org/monorepo.git
cd monorepo
git sparse-checkout set --cone services/billing libs/common
git checkout main
```

## Profiling `git-upload-pack` with Trace2

Before tuning knobs blindly, measure where time is spent using Git's built-in `GIT_TRACE2_PERF` telemetry:

```bash
GIT_TRACE2_PERF=1 git clone --no-local /var/git/repos/monorepo.git /tmp/test-clone 2>&1 | \
  grep -E "upload-pack|pack-objects|index-pack|region_leave"
```

Look for these specific signals in the trace output:
- High `pack-objects` `enumerate-objects` duration: missing or stale MIDX bitmap.
- High `write_pack` duration with low CPU: disk I/O bottleneck or delta-chain decompression overhead.
- High `index-pack` duration on the client: client CPU bottleneck resolving deltas (mitigated by `pack.threads` or pre-built bundles).

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Production Mitigation |
| :--- | :--- | :--- |
| **Bitmap Invalidation Storm** | `git gc` or `repack` runs while `upload-pack` is active, or new un-bitmapped packs accumulate faster than MIDX refreshes | Run `git multi-pack-index write --bitmap` on a schedule; use `maintenance.incremental-repack.auto` instead of full `gc` during peak hours |
| **`git-upload-pack` OOM Kills** | Concurrent full clones spawn `pack-objects` with unbounded `pack.windowMemory` and `pack.threads` | Cap `pack.windowMemory = 256m`, `pack.packSizeLimit = 2g`, `pack.threads = 2` per process, and enforce cgroup memory limits on `git-upload-pack` |
| **Promisor Remote Waterfall** | A `--filter=tree:0` client runs `git log -S` or `git grep` across history, triggering thousands of sequential single-object HTTP requests | Use `--filter=blob:none` instead of `tree:0` for developer workstations; configure `pack.useSparse = true` on the server |
| **CI Thundering Herd** | 500 runners wake up on a push event and request identical shallow packs simultaneously | Enable `bundle-uri` for base history and `uploadpack.packObjectsHook` caching for recent shallow tips |
