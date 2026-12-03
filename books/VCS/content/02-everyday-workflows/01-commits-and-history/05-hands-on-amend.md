---
title: 'Hands-On: Amend and Rewrite'
---

# Hands-On: Amend and Rewrite a Commit

Commit objects in Git are immutable: their SHA-1 or SHA-256 identifier is a cryptographic hash of the tree, parent pointer(s), author metadata, committer metadata, and commit message. "Amending" or "rewriting" a commit never mutates an existing object in place. Instead, Git writes a brand-new commit object pointing to the same parent(s) and moves the current branch reference (`HEAD`) to the new commit, leaving the previous commit unreachable except through the reflog.

## Lab Setup

Create an isolated sandbox repository in `/tmp` so every command runs cleanly without affecting any real project:

```bash
mkdir -p /tmp/vcs-amend-lab
cd /tmp/vcs-amend-lab
git init -b main
git config user.name "Alex Rivera"
git config user.email "alex@example.com"

printf "service: auth\nport: 8080\n" > config.yaml
git add config.yaml
git commit -m "feat: add initial auth config"
```

Record the original commit hash:

```bash
git log --oneline
```

```text
a1b2c3d (HEAD -> main) feat: add initial auth config
```

## Amending `HEAD` to Add a Forgotten File

Suppose you forgot to include `.gitignore` in that commit. Stage the missing file and pass `--amend --no-edit` to fold it into `HEAD` while keeping the original message:

```bash
printf "*.log\n.env\n" > .gitignore
git add .gitignore
git commit --amend --no-edit
```

Check the log and the reflog:

```bash
git log --oneline
git reflog -n 2
```

```text
e4f5a6b (HEAD -> main) feat: add initial auth config
```

```text
e4f5a6b (HEAD -> main) HEAD@{0}: commit (amend): feat: add initial auth config
a1b2c3d HEAD@{1}: commit (initial): feat: add initial auth config
```

The message is identical, but the commit hash changed (`a1b2c3d` -> `e4f5a6b`) because the root tree hash changed when `.gitignore` was added.

## Amending Only the Commit Message and Author Metadata

To fix a typo in the commit message without changing any staged files, make sure the index has no unintended staged changes (`git diff --cached --stat` is empty) and run `--amend` with `-m` or interactively without `-m`:

```bash
git commit --amend -m "feat(auth): add initial service config and gitignore"
```

By default, `--amend` preserves the original `Author` and `AuthorDate` while updating `Commit` and `CommitDate`. If you amended a commit hours later or picked up someone else's draft commit and need to reset the author timestamp to now, pass `--reset-author`:

```bash
git commit --amend --no-edit --reset-author
```

Inspect both identity pairs with `git show --format=fuller --stat HEAD`:

```bash
git show --format=fuller --stat HEAD
```

## Recovering from a Botched Amend

If an amend accidentally swept in unwanted staged changes or overwrote a carefully written commit message, `HEAD@{1}` in the reflog still points to the pre-amend commit object until garbage collection expires it (90 days by default for reachable reflog entries, 30 days for unreachable ones).

Demonstrate recovery by intentionally making a bad amend and restoring the previous commit:

```bash
printf "BROKEN=1\n" >> config.yaml
git add config.yaml
git commit --amend -m "wip: accidental amend"

# Inspect the reflog to find the pre-amend commit
git reflog -n 3
```

Restore `main` to `HEAD@{1}`:

```bash
# Option A: Keep the accidental change in the working tree as unstaged edits
git reset --mixed HEAD@{1}

# Option B: Discard the accidental change completely and match the pre-amend snapshot
git reset --hard HEAD@{1}
```

> [!TIP]
> Prefer `git reset --mixed HEAD@{1}` (the default mode of `git reset`) when you want to undo the commit rewrite without losing edits you made in the working directory.

## Rewriting an Older Commit with `--fixup` and `--autosquash`

`git commit --amend` only rewrites `HEAD`. To modify an older commit further back in a feature branch, avoid manually editing `git rebase -i` todo lists when a fixup commit can automate it.

Create two more commits so `HEAD` is ahead of the target commit:

```bash
printf "timeout: 5s\n" >> config.yaml
git commit -am "feat(auth): set default timeout"

printf "# Auth Service\n" > README.md
git add README.md
git commit -m "docs: add service README"
```

Suppose you realize `timeout: 5s` should have been `timeout: 10s` inside `"feat(auth): set default timeout"`. Find its hash and create a fixup commit:

```bash
TARGET=$(git log --grep="set default timeout" --format="%H" -n 1)
sed -i 's/timeout: 5s/timeout: 10s/' config.yaml
git add config.yaml
git commit --fixup="$TARGET"
```

Now fold the fixup commit into `$TARGET` non-interactively using `--autosquash`:

```bash
GIT_SEQUENCE_EDITOR=: git rebase -i --autosquash "${TARGET}^"
```

Setting `GIT_SEQUENCE_EDITOR=:` tells Git to accept the reordered `fixup!` todo list immediately without opening an interactive editor. Verify the final history:

```bash
git log --oneline
```

> [!NOTE]
> Use `git commit --amend` for `HEAD` and `--fixup` + `--autosquash` for earlier commits on unshared or personal feature branches. See [Git range-diff](12-git-range-diff.md) to compare branch versions before and after a rewrite.

## Failure Modes and Shared-Branch Rules

### Force-Pushing Rewritten History Safely

Because amending or rebasing replaces commit hashes, `git push` rejects updates to a remote branch that already has the old commit. On a personal pull-request branch, push with both `--force-with-lease` and `--force-if-includes`:

```bash
git push --force-with-lease --force-if-includes origin feat/auth-config
```

- `--force-with-lease` aborts the push if the remote branch moved since your last fetch.
- `--force-if-includes` (Git 2.30+) adds a second check: it aborts unless the remote tip commit is actually present in your local reflog, preventing you from overwriting commits fetched in the background by an IDE or cron job that you never integrated.

> [!CAUTION]
> Never amend or rebase commits that have already been merged to `main` or shared with teammates who have based work on them. Create a new revert or follow-up commit instead.

### Sweeping Unrelated Staged Changes into `--amend`

If you stage changes for a *different* task, forget, and run `git commit --amend -m "fix typo"`, Git folds those staged changes into the amended commit. Always run `git status --short` or `git diff --cached --stat` before `git commit --amend`.

### Cleanup

Remove the sandbox directory when finished:

```bash
cd ~
rm -rf /tmp/vcs-amend-lab
```
