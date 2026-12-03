---
title: 'Hands-On: Reset Lab'
---
# Hands-On: Reset Lab

This lab walks through five realistic recovery and undo scenarios inside an isolated temporary repository: squashing commits with `--soft`, re-splitting a commit with `--mixed`, unstaging and discarding bytes with `git restore`, recovering from an accidental `git reset --hard` via `git reflog`, and safely undoing a pushed commit with `git revert`.

## Lab Setup

Create a fresh directory in `/tmp` so nothing touches your working repositories:

```bash
mkdir -p /tmp/git-reset-lab
cd /tmp/git-reset-lab
git init -b main

# Commit 1: base application
cat <<'EOF' > app.py
def greet(name: str) -> str:
    return f"Hello, {name}"
EOF
git add app.py
git commit -m "feat: add greet function"

# Commit 2: WIP commit 1
cat <<'EOF' > config.json
{"retries": 3}
EOF
git add config.json
git commit -m "wip: add config"

# Commit 3: WIP commit 2
cat <<'EOF' >> app.py

def farewell(name: str) -> str:
    return f"Goodbye, {name}"
EOF
git add app.py
git commit -m "wip: add farewell"

git log --oneline
```

Expected output:

```text
<sha3> (HEAD -> main) wip: add farewell
<sha2> wip: add config
<sha1> feat: add greet function
```

## Exercise 1: Squash Two WIP Commits with `--soft`

Combine commits 2 and 3 into a single clean commit without re-staging files:

```bash
git reset --soft HEAD~2
git status --short
```

Both `app.py` (`M`) and `config.json` (`A`) appear in green as staged changes in the Index. Commit them together:

```bash
git commit -m "feat: add config and farewell helper"
git log --oneline
```

You now have two clean commits on `main`.

## Exercise 2: Re-Split a Commit with `--mixed`

Suppose you decide `config.json` and `farewell()` belong in separate commits. Use default (`--mixed`) reset to move `main` back one commit and clear the Index while keeping the files on disk:

```bash
git reset HEAD~1
git status --short
```

`app.py` shows as modified in the Working Tree (` M app.py`) and `config.json` shows as untracked (`?? config.json`). Stage and commit them separately:

```bash
git add config.json
git commit -m "chore: add retry config"

git add app.py
git commit -m "feat: add farewell helper"

git log --oneline
```

## Exercise 3: Surgical Unstaging and Discarding with `git restore`

Make an edit to `app.py`, stage it, and create an untracked scratch file:

```bash
echo "# debug note" >> app.py
git add app.py
echo "temp" > scratch.txt
git status --short
```

1. Unstage `app.py` while keeping `# debug note` on disk:

```bash
git restore --staged app.py
git status --short
```

`app.py` moves from `M ` (staged) to ` M` (unstaged).

2. Discard the unstaged edit in `app.py` (overwriting the Working Tree from the Index):

```bash
git restore app.py
git status --short
```

Notice `app.py` is clean, while `scratch.txt` (untracked) remains untouched. Remove `scratch.txt` cleanly:

```bash
rm scratch.txt
```

## Exercise 4: Recover from an Accidental `git reset --hard`

Simulate wiping the last two commits by mistake:

```bash
git reset --hard HEAD~2
git log --oneline
```

`main` is now back at `feat: add greet function`, and `config.json` is gone from disk. Inspect the reflog to find where `HEAD` pointed before the reset:

```bash
git reflog -n 5
```

Look for the entry right before `reset: moving to HEAD~2` (typically `HEAD@{1}`):

```bash
git reset --hard HEAD@{1}
git log --oneline
ls -la
```

Both `chore: add retry config` and `feat: add farewell helper` are back, and `config.json` is restored on disk.

> [!IMPORTANT]
> `git reset --hard` recovery works here because those changes were committed before the reset. Any uncommitted, unstaged edits in `app.py` would have been lost permanently.

## Exercise 5: Undo a Shared Commit with `git revert`

Assume `main` has been pushed to a shared remote, and `feat: add farewell helper` introduced a bug. Instead of rewriting history with `reset`, create an inverse commit:

```bash
git revert --no-edit HEAD
git log --oneline
```

Verify that `app.py` no longer contains `farewell`, while `git log` preserves the full forward-moving history:

```bash
cat app.py
```

## Cleanup

Remove the temporary lab directory when finished:

```bash
cd /tmp
rm -rf /tmp/git-reset-lab
```

## Related Chapters

- [Theory: Reset Moves Names; Restore Copies Bytes; Revert Adds a Commit](00-theory.md)
- [Soft, Mixed, and Hard Reset](01-three-modes-of-reset.md)
- [Restore, Reset, and Revert](02-restore-vs-reset-vs-revert.md)
