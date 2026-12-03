---
title: Theory
---

# Theory: The Index is a Filter; LFS is a Pointer

Git manages files across three boundaries: the **working tree** on disk, the **staging index**, and the **object database** (`.git/objects`). Controlling what enters the repository, how text is normalized across operating systems, and how large binaries are stored without bloating history all depend on hooks and filters placed between those boundaries.

## Three distinct mechanisms

| Mechanism | Boundary | Operates on | Primary use |
| :--- | :--- | :--- | :--- |
| `.gitignore` (and `exclude`) | Working tree → `git status` / `git add` | **Untracked** paths only | Keep build artifacts, caches, and local secrets out of commits |
| `.gitattributes` filters (`clean` / `smudge`, `text`, `eol`) | Working tree ↔ Index / Object DB | **Tracked** paths on `add` and `checkout` | Normalize line endings (`LF`/`CRLF`), custom diff/merge drivers, archive exclusions |
| Git LFS | Working tree ↔ Index ↔ Remote LFS server | Large binary blobs matching `.gitattributes` | Store a small SHA-256 pointer in Git while keeping binary payloads out of `.git/objects` |

### Why `.gitignore` stops at the index

`.gitignore` is not a security boundary or a post-commit filter—it is a path-matching rule consulted when Git scans **untracked** files in the working tree. Once a file is added to the index (either explicitly with `git add -f` or because it was committed before `.gitignore` was updated), Git tracks its blob in the index and `.gitignore` no longer prevents modifications from being staged or committed.

### How `.gitattributes` transforms blobs

`.gitattributes` attaches key-value attributes to path patterns. Two transformation hooks sit directly between the working tree and the object database:

- **`clean` filter (working tree → object DB):** Runs during `git add` (and `git diff` against the working tree). It converts a working-tree file into the canonical representation stored in `.git/objects`—for example, normalizing `CRLF` to `LF` or replacing a binary file with an LFS pointer.
- **`smudge` filter (object DB → working tree):** Runs during `git checkout`, `git switch`, or `git restore`. It converts the canonical blob back into the form expected on disk—for example, restoring platform line endings or hydrating an LFS pointer into the actual binary asset.

Because `clean` and `smudge` are defined per attribute in `.gitconfig` and bound to paths in `.gitattributes`, changing `.gitattributes` does **not** automatically rewrite already-committed blobs in the index. You must explicitly re-apply filters with `git add --renormalize .`.

## Why large binaries break Git without LFS

Git's object database is immutable and content-addressed: every version of every file ever committed is stored in `.git/objects` and transferred on `git clone`.

1. **Packfile bloat is permanent.** Even if you `git rm` a 500 MB model checkpoint in the next commit, every future `git clone` still downloads that 500 MB blob because it remains reachable in history.
2. **Delta compression fails on compressed binaries.** Git achieves small packfiles by storing zlib-compressed deltas between consecutive versions of text files. Formats like `.png`, `.zip`, `.mp4`, `.onnx`, or `.parquet` are already entropy-coded; a 1-byte edit produces a completely different byte stream, forcing Git to store another full 500 MB blob on every commit.

Git LFS solves this by registering a `clean`/`smudge` filter (`filter=lfs`) in `.gitattributes`:

```text
Working Tree (500 MB weights.onnx)
   │
   ▼  git add  (LFS clean filter: hashes file, caches in .git/lfs/objects/)
Index / Object DB (130-byte text pointer)
   │
   ▼  git push (pre-push hook uploads 500 MB blob to LFS server)
Remote Git + LFS Storage
```

The pointer stored in Git's object database is plain text:

```text
version https://git-lfs.github.com/spec/v1
oid sha256:4d7a214614ab2935c943f9e0ff69d22eadbb8f32b1258daaa5e2ca24d17e2393
size 524288000
```

Git clones remain fast because Git only transfers commits, trees, and tiny 130-byte pointers; LFS objects are fetched on demand for the checked-out revision (or skipped entirely in CI jobs that do not need binary assets).

## Failure modes across the three boundaries

1. **Ignoring a file after it was committed.** Adding `*.env` to `.gitignore` does nothing if `.env` is already tracked. You must remove it from the index (`git rm --cached .env`) and rotate any leaked credentials.
2. **Committing raw binaries before configuring LFS.** If a developer commits a 200 MB file without `git lfs track`, `.gitattributes` does not retroactively turn that blob into an LFS pointer. You must rewrite history with `git lfs migrate import` before pushing, or the raw binary stays in `.git/objects`.
3. **Working without `git-lfs` installed.** If a collaborator clones an LFS-enabled repository without `git-lfs` installed, the `smudge` filter is absent, so Git writes the 130-byte text pointer directly into the working tree—causing build tools to fail with corrupt-file or syntax errors.
4. **Using `--assume-unchanged` as a personal `.gitignore`.** `git update-index --assume-unchanged` is a filesystem stat optimization, not an ignore rule; `git switch`, `git pull`, or `git reset` can overwrite or abort on those files.
