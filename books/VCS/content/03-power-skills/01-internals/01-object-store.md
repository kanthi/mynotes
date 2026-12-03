---
title: The Object Store and Packfiles
---

# The Object Store and Packfiles

Every object in a Git repository lives inside `.git/objects/` in one of two physical formats: **loose objects** (one compressed file per object) or **packfiles** (concatenated, delta-compressed archives).

![Git object store architecture showing loose zlib-compressed objects in .git/objects, git gc repacking, and packfile delta compression with .idx index files](../../../images/diagram-vcs-object-store-packfile.svg)

## Loose Objects

When you run `git add` or `git commit`, Git writes new objects as **loose objects**. To avoid putting hundreds of thousands of files into a single directory, Git uses the first two hexadecimal characters of the object ID (OID) as a subdirectory name and the remaining characters as the filename:

```text
.git/objects/
├── 8a/
│   └── 3f9c12e4b019d2f7a1c8e3d5b7a9c1e3f5a7b9   # zlib-compressed object
├── info/
└── pack/
```

Each loose file is the zlib-deflated stream of `<type> <size>\0<content>`. You can reproduce Git's exact loose-object encoding and hash in Python without invoking `git`:

```python
import hashlib
import zlib

payload = b"hello internals\n"
header = f"blob {len(payload)}\0".encode()
store = header + payload

oid = hashlib.sha1(store).hexdigest()
compressed = zlib.compress(store)

print("OID:", oid)
print("Path:", f".git/objects/{oid[:2]}/{oid[2:]}")
print("Compressed bytes:", len(compressed))
```

Loose objects are fast to write incrementally, but they have two scaling limits:

1. **No cross-object delta compression**: A 1 MB source file edited by one line writes a second ~300 KB zlib file.
2. **Inode and syscall overhead**: Reading 100,000 loose files during `git log` or `git clone` thrashes the OS page cache and exhausts filesystem inodes.

## Packfiles and Delta Compression

To solve both problems, Git packs objects into `.pack` archives inside `.git/objects/pack/`, paired with `.idx` index files for O(log N) binary-search lookups by OID.

```text
.git/objects/pack/
├── pack-7e4b...a19c.pack    # Object payloads (bases + deltas)
├── pack-7e4b...a19c.idx     # Sorted OID -> byte offset in .pack
├── pack-7e4b...a19c.rev     # Reverse index (offset -> OID)
└── pack-7e4b...a19c.bitmap  # Reachability bitmap for fast clones/fetches
```

### How Delta Compression Works

When packing objects, Git sorts objects by type, filename hash, and size, then slides a comparison window (default `--window=10`, max chain `--depth=50`) across candidate objects to find the smallest binary delta.

Crucially, **Git stores the newest version of a file as a full base object and older versions as reverse deltas**:

```text
Newest blob (v3)  ──► Stored as full compressed base object
Older blob  (v2)  ──► Stored as OFS_DELTA against v3
Oldest blob (v1)  ──► Stored as OFS_DELTA against v2
```

Storing newest-as-base means checking out `HEAD` or recent commits requires zero delta reconstruction, while historical archaeology pays the delta-chain cost.

Packfiles use two delta representations:
- **`OFS_DELTA`**: Encodes a negative byte offset to the base object within the *same* packfile (compact and standard on disk).
- **`REF_DELTA`**: Encodes the full 20-byte (or 32-byte) OID of the base object (used in thin packs sent over the network, where the base already exists on the client).

Inspect packfile statistics and delta chains in any repository with `git verify-pack`:

```bash
git verify-pack -v .git/objects/pack/pack-*.idx | tail -n 10
```

```text
non delta: 1420 objects
chain length = 1: 312 objects
chain length = 2: 94 objects
.git/objects/pack/pack-7e4b...a19c.pack: ok
```

## Repacking and `git maintenance` (2025–2026)

Historically, `git gc` ran synchronously when loose objects exceeded `gc.auto` (default 6,700 objects), stalling interactive `git commit` or `git merge` commands while repacking the entire repository into a single monolithic packfile.

In modern Git (2.30+ and 2025–2026 workflows), background maintenance replaces ad-hoc `git gc` pauses with **geometric repacking** (`git repack --geometric=2`):

```bash
# Register the current repository for scheduled background maintenance
git maintenance start

# Inspect active maintenance tasks
git config --get-all maintenance.strategy
```

Geometric repacking maintains a progression of packfile sizes where each pack is at least `2x` larger than the previous one. Instead of rewriting a 4 GB base packfile every time 50 MB of new objects arrive, Git merges only the small packs until the geometric invariant holds—cutting disk write amplification dramatically.

> [!TIP]
> You can trigger an immediate geometric repack manually without waiting for the background scheduler:
> `git repack -d --geometric=2 --write-bitmap-index`

## Failure Modes and Recovery

- **Interrupted repack or disk-full corruption**: A crashed `git repack` leaves `.tmp-*` files in `.git/objects/pack/`. Safe cleanup is `git prune --expire=now` only after verifying integrity with `git fsck --full`.
- **Excessive delta depth**: Repositories with `--depth=250` aggressive repacks (`git gc --aggressive`) suffer slow checkouts on older commits. Reset to healthy defaults (`--window=10 --depth=50`) with `git repack -a -d -f`.
- **Missing base in a thin pack**: Network transfers send thin packs referencing objects already on disk; Git's `index-pack --fix-thin` appends missing bases before writing the `.pack` to `.git/objects/pack/`. If a manual `.pack` copy fails `git fsck`, rebuild its `.idx` with `git index-pack --fix-thin`.
