---
title: Commit Anatomy
---

# Commit Anatomy

Every commit in Git is a plain-text header plus message stored inside `.git/objects/` as a zlib-compressed object. Inspecting raw commit objects with `git cat-file` reveals exactly what Git hashes, signs, and transfers across remotes.

## Inspecting a Raw Commit Object

Run `git cat-file -p HEAD` in any repository to print the exact canonical payload of the current commit:

```bash
git cat-file -p HEAD
```

```text
tree 4b825dc642cb6eb9a060e54bf8d69288fbee4904
parent 9a2c4f10e8b3d7a1c6e5f4b2a9d8c7e6f5a4b3c2
author Ada Lovelace <ada@example.com> 1773580930 +0000
committer Ada Lovelace <ada@example.com> 1773580930 +0000
gpgsig -----BEGIN SSH SIGNATURE-----
 U1NIU0lHAAAAAQAAADMAAAALc3NoLWVkMjU1MTkAAAAg...
 -----END SSH SIGNATURE-----

fix(cache): bound LRU eviction to configured max bytes

Evicting only by entry count allowed large response payloads to exceed
the 256 MiB process budget under burst traffic. Track cumulative byte
size in the doubly-linked list and evict until below maxBytes.

Closes: #418
```

Check the object type and uncompressed byte size using `-t` and `-s`:

```bash
git cat-file -t HEAD   # commit
git cat-file -s HEAD   # uncompressed payload size in bytes
```

## Dissecting Each Field

### `tree`

Every commit points to exactly one root `tree` object. That root tree lists the top-level files (`blob` hashes and file modes like `100644` or `100755`) and subdirectories (nested `tree` hashes). Inspect the tree referenced by `HEAD`:

```bash
git ls-tree HEAD
```

```text
100644 blob e69de29bb2d1d6434b8b29ae775ad8c2e48c5391    .gitignore
100644 blob 3b18e512dba79e4c8300dd08aeb37f8e728b8dad    README.md
040000 tree a1b2c3d4e5f60718293a4b5c6d7e8f9012345678    src
```

### `parent`

- **Root commit**: 0 `parent` lines (the initial commit of a repository or an orphan branch).
- **Normal commit**: 1 `parent` line pointing to the previous commit.
- **Merge commit**: 2 (or more, for octopus merges) `parent` lines. The first parent is the branch you were checked out on when running `git merge`; the second parent is the branch you merged in.

Use `git rev-parse` to resolve parent pointers directly:

```bash
git rev-parse HEAD^1    # first parent
git rev-parse HEAD^2    # second parent (merge commits only)
```

### `author` vs. `committer`

Git tracks two identities and two Unix epoch timestamps (with timezone offset) on every commit:

- **`author`**: Who originally wrote the patch and when. Preserved across `git cherry-pick`, `git rebase`, and `git commit --amend` (unless `--reset-author` is passed).
- **`committer`**: Who created *this specific commit object* and when. Updated whenever a commit is amended, rebased, cherry-picked, or applied via `git am` (or by GitHub/GitLab when merging via the web UI).

Inspect both side by side with `git log --format=fuller`:

```bash
git log -n 1 --format=fuller
```

```text
commit 7f3e2d1c0b9a8f7e6d5c4b3a2f1e0d9c8b7a6f5e (HEAD -> main)
Author:     Ada Lovelace <ada@example.com>
AuthorDate: Sun Mar 15 14:22:10 2026 +0000
Commit:     Release Bot <bot@example.com>
CommitDate: Mon Mar 16 09:05:44 2026 +0000

    fix(cache): bound LRU eviction to configured max bytes
```

### `gpgsig` (Optional Cryptographic Signature)

When commit signing is enabled (`git commit -S` or `commit.gpgsign=true` with GPG or SSH keys), Git embeds the detached signature block in the `gpgsig` header over the rest of the commit payload. Verify signatures with:

```bash
git log --show-signature -n 3
# Or verify a single commit programmatically:
git verify-commit HEAD
```

### Message Structure: Subject, Body, and Trailers

Git separates the commit header from the message with a single blank line. Inside the message itself, standard tooling expects:

1. **Subject line**: First line, ideally ≤ 50–72 characters, imperative mood, no trailing period.
2. **Blank line**: Required by `git log --oneline`, `git format-patch`, and `git shortlog` to distinguish the subject from the body.
3. **Body**: Wrapped at 72 characters (for readable terminal `git log` output without horizontal scrolling), explaining context, motivation, and trade-offs.
4. **Trailers**: Key-value metadata lines at the bottom (`Signed-off-by:`, `Co-authored-by:`, `Closes:`), parsed cleanly by `git interpret-trailers`.

> [!WARNING]
> Omitting the blank line between the subject and body causes `git log --oneline` and `git format-patch` to concatenate the entire message onto one giant subject line.

## Verifying How Git Hashes a Commit

Git computes the commit ID by hashing the exact header `"commit <byte-length>\0"` followed by the raw `git cat-file -p` text:

```bash
# Compute the SHA-1 of HEAD from its raw object payload and confirm it matches
{ printf "commit %s\0" "$(git cat-file -s HEAD)"; git cat-file commit HEAD; } | sha1sum
git rev-parse HEAD
```

Both commands output the identical 40-character hex hash (or 64-character hex hash in SHA-256 repositories). Because every byte—including parent hashes, timestamps, and whitespace in the message—is included in that hash, a commit ID cryptographically certifies both the code snapshot and its entire ancestry.
