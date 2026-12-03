---
title: fsck and Repair
---

# fsck and Repair

`git fsck` is Git's primary integrity verifier. It validates the cryptographic hash, structural encoding, and graph connectivity of objects in `.git/objects/`, reporting broken links, missing objects, and unreachable history.

## Running `git fsck` Effectively

A bare `git fsck` checks loose objects and packfiles reachable from refs, `HEAD`, the index, and reflogs. For thorough diagnostics, combine flags based on what you are investigating:

```bash
# Full verification including objects inside packfiles and strict header checks
git fsck --full --strict

# Skip expensive blob decompression/hashing; verify commit/tree graph links only
git fsck --connectivity-only

# Ignore reflogs to see what would remain reachable if reflogs expired
git fsck --no-reflogs

# Write dangling commits and blobs into .git/lost-found/ for inspection
git fsck --lost-found
```

| Flag | Purpose | When to Use |
| :--- | :--- | :--- |
| `--full` | Checks packed objects as well as loose objects | Suspected packfile corruption or post-crash audit |
| `--strict` | Enforces strict formatting (e.g., sorted tree entries, valid author dates) | Auditing before enabling server-side `receive.fsckObjects` |
| `--connectivity-only` | Verifies object existence and graph links without hashing payloads | Fast CI/server health checks on multi-gigabyte monorepos |
| `--unreachable` | Prints all unreachable objects, not just root dangling objects | Hunting for specific lost trees/blobs after a bad reset |
| `--lost-found` | Writes dangling commits/blobs to `.git/lost-found/commit/` and `other/` | Recovering deleted work without reflog entries |
| `--no-reflogs` | Treats reflog entries as non-roots | Simulating what `git gc --prune=now` will delete |

## Interpreting `fsck` Diagnostics

`git fsck` outputs one line per anomaly. Distinguish informational reachability messages from true corruption:

```text
dangling commit 4b825dc642cb6eb9a060e54bf8d69288fbee4904
dangling blob 8ab686eafeb1f44702738c8b0f24f2567c36da6d
broken link from    tree 1f7a7a472abf3dd9643fd615f6da379c4acb3e3a
              to    blob e69de29bb2d1d6434b8b29ae775ad8c2e48c5391
missing blob e69de29bb2d1d6434b8b29ae775ad8c2e48c5391
error: object file .git/objects/e6/9de29bb2d1d6434b8b29ae775ad8c2e48c5391 is empty
fatal: loose object e69de29bb2d1d6434b8b29ae775ad8c2e48c5391 (stored in .git/objects/e6/9de29bb2d1d6434b8b29ae775ad8c2e48c5391) is corrupt
```

- **`dangling <type> <oid>`:** Harmless. The object is valid, but no branch, tag, `HEAD`, index, or reflog points to it.
- **`broken link from <parent> to <child>` + `missing <type> <oid>`:** A tree or commit references an object that is absent from `.git/objects/`. If this is a shallow or partial clone (`git clone --filter=...`), `missing` objects may be expected if promisor remotes are configured; otherwise, the object store is incomplete.
- **`object file ... is empty` / `is corrupt`:** Usually caused by an OS crash or full disk during `git add` or `git commit`. The zero-byte file masks any valid copy in a packfile or remote.
- **`warning in commit <oid>: badDate` / `zeroPaddedFilemode`:** Historical formatting quirks in legacy repositories (often converted from SVN/CVS). These are warnings unless `--strict` or `fsck.badDate=error` promotes them.

## Packfile Verification and Index Repair

When `git fsck --full` reports errors inside `.git/objects/pack/`, inspect the packfiles directly with `git verify-pack` and `git index-pack`:

```bash
# Verify packfile checksums and delta chains
git verify-pack -v .git/objects/pack/pack-*.idx

# Rebuild a corrupt or missing .idx file from an intact .pack file
git index-pack -v .git/objects/pack/pack-<hash>.pack
```

If a `.pack` file itself has damaged bytes, `git index-pack` will fail at the corrupt offset. Move the damaged `.pack` and `.idx` out of `.git/objects/pack/` (never delete them until recovery is complete) and extract all intact objects with `git unpack-objects -r`:

```bash
mkdir -p /tmp/damaged-pack
mv .git/objects/pack/pack-<hash>.* /tmp/damaged-pack/
git unpack-objects -r < /tmp/damaged-pack/pack-<hash>.pack
```

The `-r` (recover) flag tells `unpack-objects` to keep writing valid loose objects even after encountering corrupt entries. You can then fetch or copy only the remaining missing OIDs from a healthy remote or peer clone.

## Enforcing Integrity at Network Boundaries

In production environments, enable object validation on both client fetches and server pushes so malformed objects are rejected before entering `.git/objects/`:

```bash
# Global client protection against malformed upstream packs
git config --global fetch.fsckObjects true

# Server-side enforcement on bare repositories
git config --system receive.fsckObjects true

# Granular severity overrides for legacy repos with harmless warnings
git config receive.fsck.zeroPaddedFilemode warn
git config receive.fsck.badDate ignore
```

> [!TIP]
> Setting `transfer.fsckObjects = true` enables both `fetch.fsckObjects` and `receive.fsckObjects`. On servers hosting imported legacy repositories, keep `zeroPaddedFilemode` set to `warn` so historical commits are not rejected on mirror pushes.

## Safe Cleanup vs. Premature Pruning

Never run `git gc --prune=now` or `git prune` while troubleshooting a broken repository. Pruning permanently deletes unreachable objects that may be your only remaining copy of lost commits or staged files. Run `git fsck --full` first, restore reachability via branches or tags, and only prune after `git fsck` exits with status `0` and all expected branches are verified.
