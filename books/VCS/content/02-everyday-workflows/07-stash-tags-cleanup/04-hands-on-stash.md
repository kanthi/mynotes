---
title: 'Hands-On: Stash and Switch'
---

# Hands-On: Stash, Work on Another Branch, Apply

Context switching in the middle of unfinished work is one of the most common daily interruptions. Rather than creating throwaway "WIP" commits on a feature branch or losing uncommitted edits, `git stash` snapshots your dirty working tree and index onto a stack so you can switch branches cleanly, fix an urgent issue, and resume work.

## Lab Setup

Create a disposable repository in `/tmp` to practice the full cycle safely:

```bash
mkdir -p /tmp/stash-lab && cd /tmp/stash-lab
git init -b main

cat <<'EOF' > app.py
def greet(name: str) -> str:
    return f"Hello, {name}"
EOF

git add app.py
git commit -m "feat: initial greeting function"
```

Create a feature branch and introduce three kinds of uncommitted state: a staged change, an unstaged change, and a brand-new untracked file.

```bash
git switch -c feature/farewell

# 1. Staged modification
cat <<'EOF' > app.py
def greet(name: str) -> str:
    return f"Hello, {name}!"
EOF
git add app.py

# 2. Unstaged modification on top of the staged version
cat <<'EOF' >> app.py

def farewell(name: str) -> str:
    return f"Goodbye, {name}"
EOF

# 3. Untracked file
echo "DEBUG=true" > .env.local
git status --short
```

```text
MM app.py
?? .env.local
```

The `MM` status shows that `app.py` has both staged changes (left column) and unstaged changes (right column), while `.env.local` is untracked (`??`).

## Step 1: Stash with `-u` and a Message

Plain `git stash` skips untracked files by default. Pass `-u` (`--include-untracked`) to capture `.env.local` as well, and `-m` to attach a descriptive label:

```bash
git stash push -u -m "wip: add farewell helper and local env"
git status --short
```

```text
Saved working directory and index state On feature/farewell: wip: add farewell helper and local env
```

`git status --short` now outputs nothing—the working tree is clean.

> [!NOTE]
> `git stash save` is deprecated. Always use `git stash push` (or its shorthand `git stash`), which supports `-m`, `-u`, `-p` (interactive patch stashing), and pathspec filtering such as `git stash push -m "only app" -- app.py`.

Inspect the stash stack and its diff before switching away:

```bash
git stash list
git stash show -p stash@{0}
```

## Step 2: Switch Branches and Ship a Hotfix

Switch to `main`, create a hotfix branch, commit a fix, and merge it back into `main`:

```bash
git switch main
git switch -c hotfix/empty-name

cat <<'EOF' > app.py
def greet(name: str) -> str:
    if not name:
        return "Hello, stranger"
    return f"Hello, {name}"
EOF

git add app.py
git commit -m "fix: handle empty name in greet"

git switch main
git merge --ff-only hotfix/empty-name
git branch -d hotfix/empty-name
```

## Step 3: Return and Reapply with `--index`

Switch back to `feature/farewell`. Before applying, decide between `apply` and `pop`:

- `git stash apply`: restores the changes and **keeps** the entry in the stash list.
- `git stash pop`: restores the changes and **drops** the entry—only if the apply succeeds without conflicts.

To preserve the distinction between staged and unstaged changes that existed when you stashed, pass `--index`:

```bash
git switch feature/farewell
git stash apply --index stash@{0}
git status --short
```

```text
MM app.py
?? .env.local
```

`app.py` is back in `MM` state and `.env.local` is restored. Once you have verified everything is intact, drop the stash entry:

```bash
git stash drop stash@{0}
```

## Step 4: Handling a Conflict on `pop`

If you rebase or merge `main` into `feature/farewell` before popping a stash that touches the same lines, `git stash pop` will hit a merge conflict:

```bash
git merge main
# Suppose a stash also modified greet() on the same lines:
# git stash pop
```

When `git stash pop` encounters a conflict:

1. Git writes conflict markers into the affected files and leaves the index in an unmerged state.
2. **Git does NOT drop the stash entry**—it aborts the drop step so you do not lose your work.
3. Resolve the conflict markers, stage the resolved file with `git add <file>`, and then manually run `git stash drop` once you confirm the resolution is complete.

> [!TIP]
> If you frequently keep multiple parallel streams of work open (for example, reviewing a PR while building a feature), `git worktree add ../repo-hotfix main` checks out a second working directory linked to the same `.git` database. Worktrees eliminate the need to stash and recompile build caches during interruptions.

## Cleanup

Remove the temporary lab directory when finished:

```bash
rm -rf /tmp/stash-lab
```
