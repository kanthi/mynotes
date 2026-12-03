---
title: status, log, and diff
---

# `git status`, `git log`, `git diff`

Before staging, committing, or undoing work, you need to see three things: which files have changed (`git status`), what lines changed (`git diff`), and what history already exists (`git log`).

## `git status`: Inspecting Working Tree and Index State

`git status` compares `HEAD` to the Index (staged changes) and the Index to the Working Tree (unstaged and untracked files):

```bash
git status
```

```text
On branch main
Changes to be committed:
  (use "git restore --staged <file>..." to unstage)
        modified:   README.md

Changes not staged for commit:
  (use "git restore <file>..." to discard changes)
        modified:   app.py

Untracked files:
  (use "git add <file>..." to include in what will be committed)
        notes.txt
```

For dense terminal output, use short format (`-s`) with branch info (`-b`):

```bash
git status -sb
```

```text
## main
M  README.md
 M app.py
?? notes.txt
```

Each line starts with a two-column status code `XY`:

| Code | Meaning |
| :--- | :--- |
| `M ` (column 1) | Modified and staged in the Index |
| ` M` (column 2) | Modified in Working Tree, not staged |
| `MM` | Staged modifications **plus** newer unstaged modifications in the same file |
| `A ` | Newly added file staged in the Index |
| `D ` / ` D` | Deleted (staged / unstaged) |
| `R ` | Renamed in the Index |
| `??` | Untracked file |
| `!!` | Ignored file (shown only with `--ignored`) |

## `git diff`: Comparing the Three Trees

`git diff` takes different arguments depending on which two trees you want to compare:

| Command | Compares | Answers |
| :--- | :--- | :--- |
| `git diff` | Working Tree vs Index | What have I edited that is **not** staged yet? |
| `git diff --staged` (or `--cached`) | Index vs `HEAD` | What will the next `git commit` record? |
| `git diff HEAD` | Working Tree vs `HEAD` | What are **all** uncommitted changes (staged + unstaged)? |

Useful flags for faster review:

```bash
# Summary of changed files and line counts
git diff --stat

# Inline word-level diff (ideal for prose and config files)
git diff --word-diff

# Show 6 lines of surrounding context instead of the default 3
git diff -U6
```

> [!TIP]
> Configure `git config --global diff.algorithm histogram` to use Git's histogram diff algorithm. It produces cleaner, more readable hunks than the default Myers algorithm when functions are reordered or blocks share common lines like braces.

## `git log`: Reading Commit History

`git log` walks backward from `HEAD` along parent links:

```bash
git log -n 5
```

For daily work, combine `--oneline`, `--graph`, and `--decorate` to get a compact view of commits and branch pointers:

```bash
git log --oneline --graph --decorate -n 10
```

```text
* 8f3b21a (HEAD -> main) Validate port range at startup
* 4a9e1c2 Add initial application entrypoint and README
```

### Targeted History Queries

Narrow `git log` by patch content, files, authors, or commit messages:

```bash
# Show file change stats per commit
git log --stat -n 5

# Show full diff for each commit
git log -p -n 2

# Follow a single file's history across renames
git log --follow -p -- src/app.py

# Search commit messages
git log --grep="timeout" --oneline

# Pickaxe: find commits that added or removed a specific string
git log -S "MAX_RETRIES" --oneline
```

For deeper archaeology techniques (`-L` function history, two-dot vs three-dot ranges, and `git show`), see [Inspecting History](../04-inspecting-history/00-theory.md).

## Common Failure Modes

- **Empty output from `git diff` right before committing:** Once you run `git add`, your changes move into the Index, so `git diff` (Working Tree vs Index) prints nothing. Run `git diff --staged` to review what is about to be committed.
- **Misreading `MM` in `git status -s`:** Seeing `MM` means you staged an earlier version of the file and then edited it again. Run both `git diff --staged` and `git diff` to see each layer separately before committing.
- **History stops at a file rename:** `git log -- path/to/file.py` stops when the file had a different name unless you pass `--follow`.
- **Garbled ANSI escape codes in pager:** If `git log` or `git diff` prints raw `[33m` sequences, your `LESS` environment variable is missing `-R`. Set `git config --global core.pager "less -FRX"`.
