---
title: git rm and git mv
---

# git rm and git mv

Git tracks file contents (blobs) and directory snapshots (trees) across commits rather than storing explicit "delete" or "rename" operations. `git rm` and `git mv` are index-management commands that synchronize changes between the working tree and the staging area in a single step.

## `git rm`: Removing Files from the Index and Working Tree

Running `rm <file>` deletes a file only from the working tree; the deletion remains unstaged until you run `git add <file>`. `git rm <file>` deletes the file from the working tree **and** stages the deletion in the index immediately.

### Common `git rm` Variants

| Command | Working Tree | Index (Staging Area) | Typical Use Case |
| :--- | :--- | :--- | :--- |
| `git rm file.txt` | Deleted | Deletion staged | Permanently removing a tracked file |
| `git rm --cached file.txt` | Kept intact | Deletion staged | Untracking a file now listed in `.gitignore` |
| `git rm -f file.txt` | Deleted | Deletion staged | Removing a file with uncommitted changes |
| `git rm -r dir/` | Deleted | Deletions staged | Removing an entire tracked directory |
| `git rm -n file.txt` | Unchanged | Unchanged | Dry run to preview what would be removed |

### Safety Guards Against Data Loss

Git refuses to run `git rm file.txt` if the file in the working tree differs from the index, or if the index differs from `HEAD`. This prevents accidental loss of unpushed or unstaged edits. Override this check only when you are certain the changes should be discarded (`git rm -f`), or use `git rm --cached` to remove the file from version control without touching the copy on disk.

```bash
# Accidentally committed a local config file; stop tracking it without deleting it
git rm --cached config.local.yaml
echo "config.local.yaml" >> .gitignore
git add .gitignore
git commit -m "chore: untrack config.local.yaml"
```

## `git mv`: Moving and Renaming Tracked Files

`git mv <source> <destination>` is functionally identical to running three commands in sequence:

```bash
mv old_name.py new_name.py
git rm old_name.py
git add new_name.py
```

Both `git mv` and the manual three-step sequence produce the exact same index state and commit tree.

### How Git Detects Renames

Git does **not** record a "renamed from A to B" pointer inside commit or tree objects. Instead, commands like `git status`, `git diff`, and `git log --follow` compute renames dynamically by comparing deleted paths against added paths using a content-similarity heuristic (`diff.renames`, enabled by default with a 50% similarity threshold).

```bash
mkdir -p /tmp/mv-lab && cd /tmp/mv-lab
git init -q
printf 'line %s\n' {1..20} > app.txt
git add app.txt && git commit -q -m "feat: add app.txt"

git mv app.txt service.txt
git status --short
```

```text
R  app.txt -> service.txt
```

### The Rename-Plus-Rewrite Failure Mode

Because rename detection relies on content similarity, renaming a file **and** rewriting more than half of its lines in the same commit causes Git to report a deletion plus an unrelated addition (`D app.txt` and `A service.txt`) instead of a rename (`R`). That breaks `git log --follow service.txt` unless you pass a lower similarity threshold (such as `-M20%`).

> [!TIP]
> When refactoring a module heavily while also renaming or moving it, split the work into two commits: first commit the pure `git mv` with no content edits, then commit the code changes in the next commit. Every tool in the Git ecosystem will preserve the file's full history cleanly.

## Case-Sensitivity Collisions Across Operating Systems

macOS (APFS, default) and Windows (NTFS) use case-insensitive filesystems, whereas Linux (ext4, XFS) uses case-sensitive filesystems. On macOS or Windows, running shell `mv Readme.md README.md` leaves Git unaware of the case change because the filesystem treats both names as the same inode.

Always use `git mv` for case-only renames:

```bash
git mv Readme.md README.md
git status --short
```

```text
R  Readme.md -> README.md
```

> [!CAUTION]
> Never commit two files whose paths differ only in letter case (for example `Utils.go` and `utils.go`). While Linux accepts both files in the same directory, macOS and Windows clones will silently overwrite one file with the other during checkout, causing phantom `git status` modifications for contributors on those platforms.
