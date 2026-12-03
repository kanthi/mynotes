---
title: 'The reftable ref backend: measuring it against files, and migrating before
  Git 3.0'
---
# in each repo, after one empty commit:

Git 2.45 introduced production support for the `reftable` reference backend, and Git 3.0 makes it the default format for new repositories. For two decades, Git stored branches, tags, and remote-tracking refs using the `files` backend: one file per loose reference under `.git/refs/` plus a flat sorted text file `.git/packed-refs`. That design is simple to inspect with `cat` and `ls`, but it degrades sharply once a repository accumulates thousands of refs, high-frequency CI tag creation, or case-insensitive filesystems.

![files vs reftable for 20,000 tags: file count, disk use, timings, and the migration error](../../../images/diagram-vcs-reftable.svg)

## Why the files backend breaks at scale

Every ref in the `files` backend starts as a separate file on disk containing a 40-character (or 64-character for SHA-256) hexadecimal object ID. At 20,000 tags or branches, several filesystem and algorithmic bottlenecks compound:

1. **Inode and directory overhead**: 20,000 loose refs consume 20,000 inodes and force directory-entry scans across `.git/refs/tags/` and `.git/logs/refs/tags/`. On network filesystems or macOS APFS, `stat()` and `readdir()` latencies dominate `git status`, `git fetch`, and `git for-each-ref`.
2. **Full-file rewrites on pack and delete**: Running `git pack-refs --all` consolidates loose refs into `.git/packed-refs`, but deleting a single packed ref or updating `packed-refs` requires rewriting the entire file (`O(N)` I/O) under a `.lock` file.
3. **Non-atomic multi-ref transactions**: Updating 50 refs in one `git fetch` or `git push` acquires 50 separate `.lock` files. A crash mid-transaction can leave a subset of refs updated and the rest untouched.
4. **Case-insensitive filesystem collisions**: On macOS and Windows, `refs/heads/Feature` and `refs/heads/feature` map to the same path on disk, causing silent overwrites or lock failures even though Git treats ref names as case-sensitive.

## How reftable stores refs and reflogs

The `reftable` backend replaces `.git/refs/`, `.git/packed-refs`, and `.git/logs/` with an append-only sequence of binary table files inside `.git/reftable/`, ordered by a manifest file `.git/reftable/tables.list`.

| Property | `files` backend | `reftable` backend |
| :--- | :--- | :--- |
| Loose ref storage | One file per ref in `.git/refs/` | Binary `ref` records in `.git/reftable/*.ref` |
| Reflog storage | One file per ref in `.git/logs/` | Binary `log` records in the same `.ref` tables |
| Lookup complexity | `O(N)` dir scan (loose) / `O(log N)` (packed) | `O(log N)` via 4 KB blocks and restart points |
| Prefix compression | None | Shared prefix compression across sorted ref names |
| Multi-ref updates | Per-ref `.lock` files (non-atomic) | Single atomic table append + `tables.list` swap |
| Case sensitivity | Subject to host OS filesystem rules | Always case-sensitive (binary keys) |
| Legacy `.git/HEAD` | `ref: refs/heads/main` | `ref: refs/heads/.invalid` (guard stub) |

Each `.ref` table is divided into fixed-size blocks (4,096 bytes by default). Records are sorted lexicographically and prefix-compressed—consecutive tags like `refs/tags/v1.0.0` and `refs/tags/v1.0.1` store only the differing suffix. Periodic restart points inside each block allow binary search without decompressing every preceding record.

Because every update appends a small delta table and atomically updates `tables.list`, creating or deleting a single ref is `O(1)` in write volume regardless of total ref count. To prevent `tables.list` from growing unboundedly, `reftable` performs geometric auto-compaction on writes (merging adjacent small tables into larger ones, similar to an LSM-tree) and full compaction via `git pack-refs`.

> [!NOTE]
> In a `reftable` repository, `.git/HEAD` contains `ref: refs/heads/.invalid` and `.git/refs/heads/` contains no branch files. Git writes this stub intentionally so older tools that bypass `libgit` and read `.git/HEAD` directly fail cleanly instead of reading stale state or corrupting the repository.

## Benchmarking files vs reftable with 20,000 tags

You can measure the difference directly on Git 2.45+ using `git init --ref-format=reftable`. The script below creates two identical repositories, commits one empty commit in each, and inserts 20,000 tags via `git update-ref --stdin`:

```bash
#!/usr/bin/env bash
set -euo pipefail

bench_dir="$(mktemp -d)"
trap 'rm -rf "$bench_dir"' EXIT

for fmt in files reftable; do
  repo="$bench_dir/repo-$fmt"
  git init --ref-format="$fmt" "$repo" >/dev/null
  git -C "$repo" commit --allow-empty -m "root" >/dev/null
  oid="$(git -C "$repo" rev-parse HEAD)"

  echo "=== $fmt: inserting 20,000 tags ==="
  time python3 -c "
oid = '$oid'
for i in range(20000):
    print(f'create refs/tags/build-{i:05d} {oid}')
" | git -C "$repo" update-ref --stdin

  echo "File count in .git: $(find "$repo/.git" -type f | wc -l)"
  du -sh "$repo/.git"
  echo "--- git for-each-ref (cold) ---"
  time git -C "$repo" for-each-ref >/dev/null
  echo "--- delete 1,000 tags ---"
  time python3 -c "
for i in range(1000):
    print(f'delete refs/tags/build-{i:05d}')
" | git -C "$repo" update-ref --stdin
done
```

On typical NVMe storage, the `files` repository leaves over 20,000 files in `.git/` (consuming 80+ MB due to 4 KB filesystem block allocation per 41-byte ref file), whereas `reftable` stores all 20,000 tags and their reflogs in a handful of `.ref` tables totaling under 2 MB. Deletions and `git for-each-ref` scale with the compressed table size rather than filesystem inode traversal.

## Migrating an existing repository

Git 2.46+ provides `git refs migrate` to convert an existing repository in place without re-cloning. Always run `--dry-run` first to catch structural issues before touching `.git/`:

```bash
# 1. Verify repository health and preview migration
git fsck --full
git refs migrate --ref-format=reftable --dry-run

# 2. Perform the migration
git refs migrate --ref-format=reftable

# 3. Verify the active ref format
git rev-parse --show-ref-format
```

`git rev-parse --show-ref-format` prints `reftable` after a successful migration (or `files` before migration).

> [!WARNING]
> Check `git refs migrate` support for worktrees and submodules in your installed Git version before running on production build agents. Older Git 2.46–2.48 builds reject repositories that have linked worktrees (`git worktree list`) or active submodules, returning an error such as `migrating repositories with worktrees is not supported yet`.

### Common migration errors and fixes

- **Linked worktrees present**: Remove temporary linked worktrees with `git worktree remove <path>` or wait until your Git version supports migrating per-worktree refs.
- **Invalid ref names or corrupt loose reflog entries**: `git refs migrate` validates every ref and reflog record during conversion. Run `git fsck --full` and fix or delete malformed refs under `.git/refs/` before retrying.
- **Third-party tooling reading `.git/refs/` directly**: CI scripts, IDE plugins, or older `libgit2`, `JGit`, and `go-git` versions that parse `.git/HEAD` or `.git/refs/heads/*` from disk will fail with `refs/heads/.invalid` errors. Audit every tool that touches `.git/` directly—all tooling must invoke `git` CLI commands (`git rev-parse`, `git for-each-ref`, `git symbolic-ref`) or use a `reftable`-aware library.

### Rolling back to files

If a downstream tool breaks after migration, you can convert the repository back to the `files` backend using the same command:

```bash
git refs migrate --ref-format=files
git rev-parse --show-ref-format
```

> [!CAUTION]
> Rolling back from `reftable` to `files` on a case-insensitive filesystem (macOS or Windows) will fail or overwrite refs if the `reftable` store contains two branches whose names differ only by case (for example, `Release` and `release`). Rename colliding branches before migrating back.
