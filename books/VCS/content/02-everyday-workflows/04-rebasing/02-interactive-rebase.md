---
title: Interactive Rebase
---

# Interactive Rebase: Squash, Reorder, Fixup, Polish

Interactive rebase (`git rebase -i`) opens an editable instruction list before replaying commits, letting you rewrite, combine, split, reorder, drop, or test commits in a branch before sharing them.

## Starting an Interactive Rebase

Specify the commit immediately *before* the earliest commit you want to modify:

```bash
# Edit the last 4 commits on the current branch
git rebase -i HEAD~4

# Edit all commits since diverging from main
git rebase -i main

# Include the root (initial) commit of the repository
git rebase -i --root
```

Git lists the selected commits from **oldest at the top to newest at the bottom**—the reverse of `git log`. Each line starts with an action command, followed by the short commit hash and subject line.

```text
pick a1b2c3d feat: add token parser
pick e4f5g6h fix: handle empty header
pick i7j8k9l wip: debug logging
pick m0n1o2p test: cover expired tokens
```

## The Interactive Rebase Instruction Set

| Command | Short | Behavior |
| :--- | :--- | :--- |
| `pick` | `p` | Keep the commit as-is. |
| `reword` | `r` | Keep the commit's tree changes, but open the editor to change its message. |
| `edit` | `e` | Pause the rebase *after* applying this commit so you can amend, split, or test it. |
| `squash` | `s` | Fold this commit's changes into the previous commit and combine both messages in the editor. |
| `fixup` | `f` | Fold this commit's changes into the previous commit and discard this commit's message. |
| `fixup -C` | | Fold changes into the previous commit and replace its message with this commit's message. |
| `fixup -c` | | Same as `fixup -C`, but opens the editor to refine the final message. |
| `exec` | `x` | Run a shell command after the preceding line; abort/pause if the command exits non-zero. |
| `break` | `b` | Pause the rebase at this point without amending anything; resume with `git rebase --continue`. |
| `drop` | `d` | Omit the commit entirely (deleting the line has the same effect). |

> [!TIP]
> To reorder commits, move the corresponding lines up or down in the todo list. Moving a commit above a commit it depends on can trigger a conflict during replay.

## Common Polishing Workflows

### Splitting a Large Commit with `edit`

When one commit bundles two unrelated changes, mark that line `edit`:

```bash
# Inside the paused rebase after the target commit is applied:
git reset HEAD^          # Unstage the commit's changes into the working tree
git add -p file_a.go     # Stage only the first logical change
git commit -m "refactor: extract token validator"
git add file_b.go        # Stage the second logical change
git commit -m "feat: enforce token expiry"
git rebase --continue    # Replay the remaining commits
```

### Validating Every Commit with `exec`

A clean commit history requires that every intermediate commit builds and passes tests, not just the branch tip. Run a check after every commit automatically using `--exec` (`-x`):

```bash
git rebase -i --exec "go test ./..." main
```

Git inserts `exec go test ./...` after every `pick` line in the todo list. If any intermediate commit fails `go test ./...`, the rebase pauses on that exact commit so you can fix it with `git commit --amend` before continuing.

## Runnable Example: Polishing a Feature Branch

This script creates a branch with four messy commits and uses `GIT_SEQUENCE_EDITOR` to script an interactive rebase that rewords a commit, drops a debug commit, and folds a fixup:

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -b main
git config user.name "Engineer"
git config user.email "engineer@example.com"

echo "base" > app.py
git add app.py && git commit -m "chore: init"

git switch -c feat-auth
echo "def login(): return True" >> app.py
git add app.py && git commit -m "add login"

echo "print('DEBUG')" >> app.py
git add app.py && git commit -m "debug print"

echo "# auth module" | cat - app.py > tmp && mv tmp app.py
git add app.py && git commit -m "fix: add module header"

echo "def logout(): return True" >> app.py
git add app.py && git commit -m "feat: add logout"

echo "=== Before interactive rebase ==="
git log --oneline main..HEAD

# Script the todo list: reword commit 1, drop debug commit 2, fixup commit 3 into 1, keep commit 4
GIT_SEQUENCE_EDITOR='python3 -c "
import sys
p = sys.argv[1]
lines = open(p).readlines()
c1 = lines[0].replace(\"pick \", \"reword \", 1)
c2 = lines[1].replace(\"pick \", \"drop \", 1)
c3 = lines[2].replace(\"pick \", \"fixup \", 1)
c4 = lines[3]
# Move fixup c3 right after c1 so it folds into c1
open(p, \"w\").writelines([c1, c3, c2, c4])
"' GIT_EDITOR='python3 -c "
import sys
p = sys.argv[1]
open(p, \"w\").write(\"feat: implement login flow\\n\")
"' git rebase -i main

echo "=== After interactive rebase ==="
git log --oneline main..HEAD
```

## Failure Modes and Edge Cases

- **Reordering dependent commits**: Moving a commit that edits line 10 of `app.py` ahead of the commit that created line 10 will fail with a conflict. Keep creation commits ahead of modification commits.
- **Accidental `drop` of mixed changes**: Dropping a commit removes *all* changes in that commit. If it contained one needed line alongside debug code, use `edit` instead of `drop` and unstage only what you want to keep.
- **Forgetting `--continue` after `edit`**: After amending a paused commit, you are in detached `HEAD` state. Always run `git rebase --continue` (or `git rebase --abort` to cancel) before switching branches.
- **Rebasing across merge commits**: Standard `git rebase -i` flattens merge commits in the range. If you must preserve merge topology, pass `--rebase-merges` (`-r`).

For automated `fixup!` workflows that eliminate manual line reordering, see [autosquash and fixup](08-autosquash-and-fixup.md). For automated test runs during rebase, see [Rebase Exec](09-rebase-exec.md).
