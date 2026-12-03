---
title: The Add/Commit Cycle
---

# The Add/Commit Cycle

Recording a change in Git is a two-step operation: `git add` copies selected changes into the staging area (the Index), and `git commit` writes the staged snapshot as an immutable commit in history.

## Step 1: Staging Changes with `git add`

Create or modify files in your working tree, then stage only the paths that belong in the next commit:

```bash
printf 'print("hello")\n' > app.py
printf '# Demo\n' > README.md
git add app.py README.md
```

Use targeted forms of `git add` depending on what you want to include:

| Command | Scope |
| :--- | :--- |
| `git add app.py` | Stages a single file (new, modified, or deleted) |
| `git add src/` | Stages all non-ignored changes under `src/` |
| `git add -u` | Stages modifications and deletions of **already tracked** files only; ignores untracked files |
| `git add -A` | Stages all additions, modifications, and deletions across the **entire repository** |
| `git add -p` | Interactively stages individual diff hunks within modified files |

For splitting mixed edits in a single file into separate commits, see [interactive staging](07-interactive-add.md).

> [!TIP]
> Prefer `git add <path>` or `git add -u` over `git add .` or `git add -A` when working in repositories with generated files, local scripts, or `.env` files. Explicitly naming paths prevents accidental commits of untracked artifacts.

### Staging Writes Objects Immediately

When you run `git add app.py`, Git hashes the file contents, compresses the data, and writes a blob object into `.git/objects/` right away, updating `.git/index` to point `app.py` to that hash.

If you edit `app.py` again *after* running `git add app.py`, the Index still holds the earlier version:

```bash
echo 'print("v1")' > app.py
git add app.py
echo 'print("v2")' > app.py
git status -s
```

```text
MM app.py
```

The first `M` indicates `app.py` differs between `HEAD` and the Index (`v1`); the second `M` indicates it differs between the Index and the Working Tree (`v2`). Running `git commit` now records `v1`, not `v2`. Run `git add app.py` again if you want `v2` in the commit.

## Step 2: Recording a Snapshot with `git commit`

Once `git status` shows the exact set of staged changes you want, record the commit:

```bash
git commit -m "Add initial application entrypoint and README"
```

```text
[main (root-commit) 4a9e1c2] Add initial application entrypoint and README
 2 files changed, 2 insertions(+)
 create mode 100644 README.md
 create mode 100644 app.py
```

For anything beyond a trivial one-line change, omit `-m` so Git opens your configured editor, or pass `-v` (`git commit -v`) to display the full staged diff below the commit message comment block while you write:

```bash
git commit -v
```

You can also pass multiple `-m` flags to supply a subject and body from the command line:

```bash
git commit \
  -m "Validate port range at startup" \
  -m "Reject ports outside 1-65535 before binding the socket so invalid config fails fast."
```

### Commit Message Structure

Production teams rely on consistent commit messages for `git log --oneline`, release notes, and `git bisect`:

- **Subject line (line 1):** Imperative mood ("Add...", "Fix...", "Remove..."), 50 characters or fewer, no trailing period.
- **Blank line (line 2):** Separates the subject from the body (tools like `git log --oneline` and `git shortlog` depend on this blank line).
- **Body (line 3+):** Wrapped at 72 characters; explains *why* the change was made, constraints considered, and any operational impact.

> [!NOTE]
> `git commit -a` (or `git commit -am "..."`) is a shortcut that stages all modified and deleted **tracked** files before committing. It never stages brand-new untracked files, and it bypasses careful review of what is being committed.

## Common Failure Modes

- **Identity not configured:** If `user.name` or `user.email` is unset, `git commit` aborts with `Author identity unknown`. Configure them via [Git identity settings](../02-install-and-config/03-identity.md) before committing.
- **Committing before `.gitignore` exists:** Running `git add .` in a fresh project before creating a `.gitignore` file stages virtualenvs, `node_modules/`, build caches, and secrets. Always add [`.gitignore`](06-gitignore.md) in your first commit.
- **Forgetting new files with `git commit -a`:** Creating `new_module.py`, editing `app.py`, and running `git commit -am "Add module"` commits `app.py` while leaving `new_module.py` untracked—often breaking CI immediately after push.
- **Empty commit abort:** Running `git commit` with nothing staged fails with `nothing to commit`. If you intentionally need a marker commit (for example, to trigger CI), pass `--allow-empty`.
