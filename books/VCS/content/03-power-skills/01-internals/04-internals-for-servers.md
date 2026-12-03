---
title: Internals That Affect Servers
---

# Internals That Affect Servers

A single developer laptop runs `git log` and `git commit` for one user; a Git server runs `git-upload-pack` (clones and fetches) and `git-receive-pack` (pushes) concurrently for hundreds of developers and CI runners. Server reliability depends directly on how Git negotiates packs, stores refs, and isolates incoming objects.

## Wire Protocol v2 and Negotiation

In legacy Wire Protocol v1, every `git fetch` began with the server dumping **every single ref** in the repository (`refs/heads/*`, `refs/tags/*`, `refs/pull/*/head`) before the client could even say which branch it wanted. On a monorepo with 200,000 refs, a no-op `git fetch` wasted tens of megabytes of bandwidth per CI job.

**Wire Protocol v2** (enabled by default in modern Git clients and servers) fixes this with stateless, capability-driven commands:

- **`ls-refs`**: The client sends ref-prefix filters (for example `refs/heads/main`), so the server advertises only matching refs.
- **`fetch`**: Supports `want`/`have` negotiation, server-side shallow/partial clone filters, and `packfile-uris` (allowing the server to offload huge base packfiles to a CDN).

Verify that a remote speaks Protocol v2 with:

```bash
GIT_TRACE_PACKET=1 git ls-remote origin refs/heads/main 2>&1 | head -n 5
```

```text
packet:          git< version 2
packet:          git< agent=git/...
packet:          git< ls-refs=unborn
packet:          git< fetch=shallow wait-for-done filter
```

## Packfile Generation, Memory Caps, and Bitmaps

When a client runs `git clone` or `git fetch`, the server spawns `git-pack-objects` to assemble a packfile containing the requested objects. Without tuning, concurrent clones can exhaust server RAM and CPU:

- **Reachability bitmaps (`pack.writeBitmaps = true` / `multi-pack-index --bitmap`)**: Essential on servers. Without bitmaps, every `git clone` walks the entire commit-tree-blob graph from scratch. With bitmaps, the server computes the reachable object set via bitwise operations in milliseconds.
- **Memory caps for delta compression**: Large monorepos with deep histories can cause `git-pack-objects` to allocate gigabytes per clone thread. Cap memory per thread in the server's bare repo or global config:

```ini
[pack]
    threads = 4
    windowMemory = 512m
    packSizeLimit = 2g
    deltaCacheSize = 256m
```

- **Partial and shallow clones**: `uploadpack.allowFilter = true` enables `--filter=blob:none` (blobless clones) and `--filter=tree:0` (treeless clones) for CI runners, drastically reducing network egress at the cost of extra server `pack-objects` work when clients lazily fetch missing blobs.

> [!IMPORTANT]
> If a server hosts multiple packfiles (common with geometric repacking), enable `multi-pack-index` with `--bitmap` (`git multi-pack-index write --bitmap`). Single-pack `.bitmap` files only cover one packfile; a multi-pack bitmap covers the entire repository.

## Ref Storage Scaling: `packed-refs` vs `reftable`

Every branch, tag, and PR ref (`refs/pull/12345/head`) is a reference. Historically, Git stored each ref as either a loose file under `.git/refs/` or a sorted line in `.git/packed-refs`.

On busy servers, `packed-refs` creates two severe bottlenecks:
1. **Lock contention**: Updating or deleting a packed ref acquires `packed-refs.lock` and rewrites the entire file. Under high CI concurrency, pushes fail with `cannot lock ref 'refs/heads/...': Unable to create '.../packed-refs.lock': File exists`.
2. **Directory scan overhead**: Hundreds of thousands of loose ref files degrade filesystem metadata performance.

**The `reftable` backend** (introduced in Git 2.45, 2024, and standardizing through 2025–2026) replaces loose files and `packed-refs` with binary, block-compressed, prefix-encoded tables under `.git/reftable/`:

```bash
# Initialize a bare server repository using the reftable backend
git init --bare --ref-format=reftable /srv/git/monorepo.git
```

`reftable` delivers O(log N) binary-search lookups, atomic multi-ref transactions, built-in reflog storage, and lock-free concurrent readers.

## `git-receive-pack` and the Quarantine Environment

When a client runs `git push`, `git-receive-pack` does **not** write incoming objects directly into `.git/objects/pack/`. Instead, Git:

1. Creates a temporary quarantine directory (`.git/objects/incoming-XXXXXX`).
2. Unpacks or indexes the pushed packfile inside that quarantine directory.
3. Runs server-side validation (`transfer.fsckObjects = true`) and `pre-receive` / `update` hooks with `GIT_OBJECT_DIRECTORY` pointing to the quarantine.
4. Migrates the objects into the main object store **only if** all checks and hooks exit `0`.

If a `pre-receive` hook rejects a push (for example, due to a secret scanner or size limit), Git deletes the quarantine directory immediately—leaving zero unreferenced garbage in the main repository.

> [!CAUTION]
> Always enable `transfer.fsckObjects = true` (or `receive.fsckObjects = true`) on Git servers. It prevents clients from pushing malformed trees, broken OIDs, or objects with known SHA-1 collision signatures.

## Server Failure Modes

- **`packed-refs.lock` timeouts under heavy CI**: Caused by thousands of ephemeral PR/CI refs stored in `packed-refs` with concurrent pushes. Migrate busy repositories to `--ref-format=reftable` or prune stale `refs/pull/*` refs regularly.
- **OOM kills during `git-pack-objects`**: Triggered by simultaneous full clones of large repositories without `pack.windowMemory` limits or reachability bitmaps. Precompute multi-pack bitmaps and bound `pack.threads` and `pack.windowMemory`.
- **Client `fetch --unshallow` storms**: CI pipelines that clone with `--depth=1` and then run `git fetch --unshallow` force the server to compute custom non-bitmap packs. Use `--filter=blob:none` instead of `--depth=1` when full commit history is needed, or cache bare mirrors on CI runners.
