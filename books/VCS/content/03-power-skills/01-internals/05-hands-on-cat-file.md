---
title: 'Hands-On: git cat-file'
---

# Hands-On: git cat-file

`git cat-file` is Git's primary plumbing command for reading raw objects directly from `.git/objects/` without porcelain formatting. Mastering it lets you inspect commits, trees, blobs, and tags at the exact byte level Git stores them.

## Core Inspection Flags

| Flag | Purpose |
| :--- | :--- |
| `git cat-file -t <rev>` | Print the object type (`blob`, `tree`, `commit`, or `tag`) |
| `git cat-file -s <rev>` | Print the uncompressed payload size in bytes |
| `git cat-file -p <rev>` | Pretty-print the object's contents |
| `git cat-file -e <rev>` | Check whether the object exists (exit `0` if valid, non-zero otherwise) |

## Walkthrough: Tracing a Commit Graph by Hand

Create a small scratch repository with a subdirectory, a symlink, an executable script, and an annotated tag:

```bash
mkdir catfile-lab && cd catfile-lab
git init -b main
mkdir -p src
echo "print('v1')" > src/app.py
printf '#!/bin/sh\necho ok\n' > run.sh
chmod +x run.sh
ln -s src/app.py latest.py

git add src/app.py run.sh latest.py
git commit -m "feat: initial layout"
git tag -a v0.1.0 -m "First release"
```

### 1. Inspect the Annotated Tag

```bash
git cat-file -t v0.1.0
git cat-file -p v0.1.0
```

```text
tag
object 4b9e2c1a7d3f8e0b5c2a4d6f8e0b1c3a5d7f9e1b
type commit
tag v0.1.0
tagger Dev User <dev@example.com> 1775120400 +0000

First release
```

### 2. Inspect the Commit Object

Follow the `object` OID (or pass `HEAD` directly):

```bash
git cat-file -p HEAD
```

```text
tree 9c3a1f7e2d4b8c0a6e1f3d5b7a9c0e2f4a6b8d0c
author Dev User <dev@example.com> 1775120400 +0000
committer Dev User <dev@example.com> 1775120400 +0000

feat: initial layout
```

If the commit were signed with GPG or SSH, a `gpgsig` multi-line header would appear immediately after `committer`.

### 3. Inspect the Root Tree and Subtree

Pass the `tree` OID (or use the revision shorthand `HEAD^{tree}`) to `git cat-file -p`:

```bash
git cat-file -p 'HEAD^{tree}'
```

```text
120000 blob 8f4a2e...    latest.py
100755 blob 3d91c0...    run.sh
040000 tree 6a1b7c...    src
```

Each entry encodes:
- **Mode**: `100644` (regular file), `100755` (executable file), `120000` (symlink), `040000` (directory/subtree), or `160000` (gitlink/submodule).
- **Type**: `blob` or `tree`.
- **OID**: The 40-char (or 64-char) hash of the child object.
- **Name**: Entry filename.

You can also address nested paths directly with `<rev>:<path>`:

```bash
# Inspect the blob inside src/app.py without looking up intermediate tree hashes
git cat-file -p HEAD:src/app.py
git cat-file -p HEAD:latest.py   # Prints the symlink target: src/app.py
```

## High-Throughput Audits with `--batch` and `--batch-check`

Spawning `git cat-file -s` in a shell loop over 50,000 objects takes minutes due to process-creation overhead. Use `--batch-check` to stream thousands of object queries through a single `git cat-file` process.

### Find the 10 Largest Blobs in Repository History

```bash
git rev-list --objects --all \
  | git cat-file --batch-check='%(objecttype) %(objectsize) %(objectname) %(rest)' \
  | awk '$1 == "blob" { print $2, $3, $4 }' \
  | sort -nr \
  | head -n 10
```

```text
14829104 7a3f9c... assets/demo-recording.mp4
2048112  1c8e4d... dist/bundle.js
...
```

Here:
- `git rev-list --objects --all` emits `<oid> <path>` for every reachable object.
- `%(rest)` preserves the `<path>` field that followed the OID on stdin.
- `--batch-check` prints metadata only (no payload), making the scan nearly instantaneous even on large repositories.

> [!TIP]
> When writing a script that reads raw object payloads via `git cat-file --batch`, never split output by newlines—binary blobs contain `\n` bytes. Parse the `<oid> <type> <size>\n` header line, read **exactly `size` bytes**, and then consume the single trailing `\n` delimiter.

## Failure Modes and Gotchas

- **Corrupting your terminal with binary blobs**: Running `git cat-file -p <blob>` on a PNG, compiled binary, or gzip file prints raw control characters to stdout. Check `-t` and `-s` first, or pipe `-p` through `xxd | head` / `file -`.
- **Confusing `git cat-file -p` with `git show`**: `git show HEAD` runs a diff against `HEAD`'s parent and formats author dates; `git cat-file -p HEAD` prints the literal raw commit object stored in `.git/objects/`.
- **Lazy-fetch stalls in partial clones**: In a repository cloned with `--filter=blob:none`, calling `git cat-file -p <missing-blob>` triggers a network fetch from the promisor remote. Pass `--batch-check` with `GIT_NO_LAZY_FETCH=1` (or `git cat-file -e` in scripts) if you want to check local presence without network I/O.
