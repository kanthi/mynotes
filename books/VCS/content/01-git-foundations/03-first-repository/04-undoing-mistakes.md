---
title: Undoing Mistakes
---

# Undoing Mistakes

Git's undo commands depend on **where** the mistake lives: in your Working Tree, in the Index, in a local unpushed commit, or in a commit already pushed to a shared remote. Choosing the right command avoids losing work or rewriting shared history.

## Undo Decision Matrix

| Where the Mistake Lives | Goal | Command | Rewrites History? | Destructive? |
| :--- | :--- | :--- | :--- | :--- |
| Index (staged) | Unstage, keep edits on disk | `git restore --staged <file>` | No | No |
| Working Tree (unstaged) | Discard local edits | `git restore <file>` | No | **Yes** |
| Working Tree (untracked) | Delete untracked files | `git clean -fd` | No | **Yes** |
| Last local commit | Fix message or add staged files | `git commit --amend` | Yes (local) | No |
| Last local commit | Undo commit, keep changes staged | `git reset --soft HEAD~1` | Yes (local) | No |
| Last local commit | Undo commit, keep changes on disk | `git reset --mixed HEAD~1` | Yes (local) | No |
| Pushed / shared commit | Undo safely with a new commit | `git revert <hash>` | No | No |

## Undoing Before You Commit

### Unstaging a File (`git restore --staged`)

If you staged a file by mistake (`git add secrets.env` or `git add debug.py`), remove it from the Index while leaving your working copy untouched:

```bash
git restore --staged debug.py
```

Legacy equivalent (still common in older scripts): `git reset HEAD -- debug.py`.

### Discarding Unstaged Edits (`git restore`)

To throw away unstaged modifications in `app.py` and restore the version from the Index (or `HEAD`):

```bash
git restore app.py
```

To discard only specific hunks interactively instead of the whole file:

```bash
git restore -p app.py
```

> [!CAUTION]
> `git restore <file>` (without `--staged`) permanently overwrites your Working Tree file. Unstaged edits were never hashed into `.git/objects/`, so Git cannot recover them once discarded.

### Removing Untracked Files (`git clean`)

`git restore` does not touch untracked files. Preview what `git clean` would delete with `-n` (dry run) before passing `-f`:

```bash
git clean -nd
# Review the list, then delete:
git clean -fd
```

Never add `-x` (`git clean -fdx`) casually: `-x` ignores `.gitignore` rules and deletes `.env` files, local IDE settings, and downloaded dependencies.

## Undoing Local Commits (Not Yet Pushed)

### Fixing the Most Recent Commit (`git commit --amend`)

If you committed with a typo in the message or forgot one file:

```bash
git add forgotten_test.py
git commit --amend -m "Add port validation and unit tests"
```

If the existing message is already accurate, keep it with `--no-edit`:

```bash
git add forgotten_test.py
git commit --amend --no-edit
```

`--amend` replaces the tip commit with a new commit hash. Only amend commits that exist solely on your machine.

### Unrolling the Last Commit (`git reset`)

To undo the last commit while keeping your code edits:

```bash
# Undo commit, keep changes staged in the Index
git reset --soft HEAD~1

# Undo commit, keep changes unstaged in the Working Tree (default mode)
git reset HEAD~1
```

## Undoing Pushed Commits (`git revert`)

Once a commit has been pushed to a shared branch (`main`, `release/*`), do **not** amend or reset it—rewriting shared history forces every collaborator to reconcile diverged branches. Instead, create a new commit that applies the exact inverse diff:

```bash
git revert 8f3b21a
```

Git opens your editor with a pre-filled `Revert "Validate port range at startup"` message and records a new commit on top of history. Pass `--no-edit` in automated scripts to accept the default message.

## Recovering Lost Commits with `git reflog`

If you ran `git reset --hard HEAD~1` or amended away a commit you actually needed, Git keeps unreachable commit objects in `.git/objects/` until garbage collection expires them (typically 30–90 days). Inspect `git reflog` to find the previous `HEAD` hash:

```bash
git reflog -n 5
```

```text
8f3b21a (HEAD -> main) HEAD@{0}: reset: moving to HEAD~1
c19d440 HEAD@{1}: commit: Add retry backoff logic
4a9e1c2 HEAD@{2}: commit (initial): Initial commit
```

Restore the lost commit by resetting back to `c19d440` or creating a recovery branch at that hash:

```bash
git switch -c recover-backoff c19d440
```

## Common Failure Modes

- **Confusing `git restore <file>` with `git restore --staged <file>`:** Omitting `--staged` discards your working tree edits instead of merely unstaging them. Always double-check `--staged` when unstaging.
- **Amending or resetting after `git push`:** Changing commit hashes on a pushed branch causes `non-fast-forward` rejections on your next push and breaks teammates' local branches. Use `git revert` on shared branches.
- **Assuming `git reflog` saves uncommitted work:** Reflog only tracks movements of `HEAD` and branch refs between *commits*. Work that was never committed (or at least `git add`-ed as a dangling blob) cannot be recovered from reflog.
