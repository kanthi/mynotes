---
title: 'stash branch: turn a stash into a real branch'
---

# stash branch: turn a stash into a real branch

Applying an old stash onto a branch that has moved forward often produces unnecessary merge conflicts. `git stash branch` avoids those conflicts by creating a new branch at the exact commit where the stash was originally recorded, applying the stashed changes there, and dropping the stash entry.

## How a Stash Stores Its Base Commit

A stash entry is not a raw diff—it is a merge commit stored in `.git/refs/stash` (with history in the stash reflog). That commit records:

1. **Parent 1**: the `HEAD` commit at the moment `git stash` ran.
2. **Parent 2**: a commit representing the staged index state at stash time.
3. **Parent 3** (when `-u` or `-a` was used): a commit holding untracked or ignored files.

Because Parent 1 is always the exact base commit, Git knows precisely which tree the stashed diff was generated against.

```bash
# Inspect the parent commits of the latest stash
git log --oneline --graph -n 3 stash@{0}
```

## Why `git stash pop` Fails on Diverged History

Suppose you stashed changes on commit `A`, then pulled 20 commits or rewrote files on `main` up to commit `Z`. Running `git stash pop` on `Z` forces Git to perform a 3-way merge between `A` (stash base), `Z` (current `HEAD`), and the stashed working tree. Renamed files, refactored functions, and deleted lines all collide at once.

`git stash branch <branch-name> [<stash>]` sidesteps the 3-way merge against `Z`:

1. Checks out a new branch `<branch-name>` pointing directly to commit `A` (Parent 1 of the stash).
2. Applies the stashed working tree and index changes onto `A`—guaranteed to apply with **zero conflicts**.
3. Drops `<stash>` from the stash list if the checkout and application succeed.

## Runnable Example: Rescuing a Conflicting Stash

Set up a repository where `main` diverges after a stash is created:

```bash
mkdir -p /tmp/stash-branch-lab && cd /tmp/stash-branch-lab
git init -b main

cat <<'EOF' > config.yaml
port: 8080
log_level: info
EOF

git add config.yaml
git commit -m "chore: initial config"

# Make a local change and stash it
cat <<'EOF' > config.yaml
port: 9090
log_level: debug
EOF
git stash push -m "wip: local port and debug logging"

# Meanwhile, main moves forward and refactors the same lines
cat <<'EOF' > config.yaml
server:
  port: 8080
  log_level: warn
EOF
git commit -am "refactor: nest config under server key"
```

Attempting `git stash pop` on `main` now produces a conflict:

```bash
git stash pop
```

```text
Auto-merging config.yaml
CONFLICT (content): Merge conflict in config.yaml
The stash entry is kept in case you need it again.
```

Abort the conflicted merge on `main` and turn the stash into its own branch instead:

```bash
git restore --staged --worktree config.yaml
git stash branch feature/debug-config stash@{0}
```

```text
Switched to a new branch 'feature/debug-config'
On branch feature/debug-config
Changes not staged for commit:
  (use "git add <meta>..." to update what will be committed)
  (use "git restore <meta>..." to discard changes)
        modified:   config.yaml

Dropped stash@{0} (a1b2c3d4...)
```

`feature/debug-config` now sits cleanly on the original commit with your edits intact. Commit the work and then integrate `main` using your normal rebase or merge workflow:

```bash
git commit -am "wip: local port and debug logging"
git rebase main
```

Rebasing a real branch gives you full access to `git rebase --abort`, `git rerere`, and `merge.conflictStyle = zdiff3`—tools that are awkward or unavailable during a raw `stash pop`.

> [!TIP]
> If you do not specify `<stash>`, `git stash branch <name>` defaults to `stash@{0}`. To target an older entry, pass its ref explicitly, such as `git stash branch fix-old stash@{2}`.

## Failure Modes

### Dirty Working Tree Blocks Checkout

If your current working directory has uncommitted changes that collide with switching back to commit `A`, `git stash branch` aborts before modifying anything and preserves the stash. Commit, stash, or restore your current changes first.

### Branch Name Already Exists

`git stash branch` refuses to overwrite an existing branch name. Choose a unique branch name or delete the stale branch before running the command.

### Recovering an Accidentally Dropped Stash

If a stash was dropped prematurely via `git stash drop` or `git stash clear`, its commit object remains in `.git/objects/` until garbage collection runs. Locate dangling stash commits with:

```bash
git fsck --unreachable | grep commit
```

Inspect candidate hashes with `git show <hash>` and restore one into a branch with `git stash branch recovered <hash>`.

Clean up the lab when done:

```bash
rm -rf /tmp/stash-branch-lab
```
