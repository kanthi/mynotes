---
title: 'autosquash and fixup: fold fix commits into their targets'
---

# autosquash and fixup: fold fix commits into their targets

During code review or local testing, you often fix a bug that belongs in an earlier commit on your branch. Instead of amending manually with interactive rebase or leaving noisy `fix PR feedback` commits in history, `git commit --fixup` and `git rebase -i --autosquash` automate both targeting and folding.

## Creating Fixup and Squash Commits

Target an earlier commit by its SHA, relative reference (`HEAD~2`), or commit-message search (`:/"<text>"`):

```bash
# Fold staged changes into the target commit and discard this fixup message
git commit --fixup=<target-commit>

# Fold staged changes AND open the editor to combine/edit the target's message
git commit --squash=<target-commit>
```

Git records the intent directly in the new commit's subject line:

- `fixup! feat: add rate limiter`
- `squash! feat: add rate limiter`

### Modern `--fixup` Variants (Git 2.32+)

| Flag | Behavior during `--autosquash` |
| :--- | :--- |
| `--fixup=<commit>` | Folds code changes into `<commit>` (`fixup`); discards the fixup commit's message. |
| `--fixup=reword:<commit>` | Keeps the commit's message edits (creates an empty commit with `--allow-empty` if no files changed) and replaces `<commit>`'s message without opening an editor. |
| `--fixup=amend:<commit>` | Folds code changes into `<commit>` *and* opens the editor to amend `<commit>`'s message (`fixup -c`). |

> [!TIP]
> You can target commits cleanly without copying hashes using Git's revision search syntax:
> ```bash
> git commit --fixup=:/"rate limiter"
> ```
> This searches backward from `HEAD` for the most recent commit whose message contains `rate limiter`.

## Automating Folding with `--autosquash`

When you run `git rebase -i --autosquash <base>`, Git automatically:

1. Moves every `fixup!` and `squash!` commit immediately below its matching target commit in the todo list.
2. Changes its command from `pick` to `fixup`, `fixup -c`, `fixup -C`, or `squash`.

Enable this behavior permanently for all interactive rebases:

```bash
git config --global rebase.autoSquash true
```

To fold all `fixup!` commits without manually reviewing the todo list in an editor, override `GIT_SEQUENCE_EDITOR` to a no-op (`:`):

```bash
GIT_SEQUENCE_EDITOR=: git rebase -i --autosquash main
```

## Runnable Example: Review-Fix Workflow with `autosquash`

This script creates three commits, records a code fix against the first commit and a message fix against the second commit, and folds them automatically:

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -b main
git config user.name "Engineer"
git config user.email "engineer@example.com"

echo "init" > README.md
git add README.md && git commit -m "chore: init"

git switch -c feat/auth
echo "timeout = 5" > auth.py
git add auth.py && git commit -m "feat: add auth client"

echo "retries = 3" > retry.py
git add retry.py && git commit -m "add retry config"

echo "cache = True" > cache.py
git add cache.py && git commit -m "feat: add token cache"

# Review fix 1: timeout should be 10 in the first commit
echo "timeout = 10" > auth.py
git add auth.py
git commit --fixup=:/"add auth client"

# Review fix 2: improve the second commit's message without changing files
git commit --allow-empty --fixup=reword::/"add retry config" -m "feat: configure 3 auth retries"

echo "=== Before autosquash ==="
git log --oneline main..HEAD

# Fold automatically without opening an editor
GIT_SEQUENCE_EDITOR=: git rebase -i --autosquash main

echo "=== After autosquash ==="
git log --oneline main..HEAD
```

The five commits collapse cleanly into three polished commits, with `timeout = 10` folded into `feat: add auth client` and the second commit's message updated to `feat: configure 3 auth retries`.

## Failure Modes and Gotchas

> [!IMPORTANT]
> `rebase.autoSquash = true` only applies to **interactive** rebases (`git rebase -i`). Running `git rebase main` without `-i` ignores `fixup!` prefixes and leaves them as standalone commits.

- **Ambiguous subject-line matching**: `--autosquash` matches `fixup! <subject>` by comparing the text after `fixup! ` against commit subjects in the rebase range. If two commits share the exact same subject line, or you already reworded the target commit in an earlier rebase, `--autosquash` will match the wrong commit or leave the `fixup!` commit untouched.
- **Un-squashed `fixup!` commits reaching `main`**: Never merge a PR that still contains `fixup!` commits. Many teams enforce a CI check or `commitlint` rule that rejects PRs with `fixup!` or `squash!` prefixes when using rebase-and-merge.
- **`--fixup=reword:` without `--allow-empty`**: If you have no staged file changes and want to fix only a commit message, you must pass `--allow-empty` alongside `git commit --fixup=reword:<sha>`.

For full manual control over todo-list instructions, see [Interactive Rebase](02-interactive-rebase.md) and [Hands-On: Clean Up a Messy History](06-hands-on-messy-history.md).
