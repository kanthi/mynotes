---
title: Amending a Commit Message
---

# Amending and Fixing an Incorrect Commit Message

Typos, missing issue references, wrong Conventional Commit types, or forgotten files in the most recent commit are routine. Because Git commits are immutable, fixing a commit message means creating a replacement commit object and updating the branch pointer.

## Fixing the Most Recent Commit with `git commit --amend`

To edit only the commit message of `HEAD` without changing the staged snapshot:

```bash
# Opens your configured $EDITOR with the existing commit message
git commit --amend
```

To replace the message inline from the command line without opening an editor:

```bash
git commit --amend -m "fix(auth): validate token audience before expiry"
```

Verify the replacement by comparing `git log -n 1` and `git reflog -n 2`:

```bash
git reflog -n 2
```

```text
e4f8a12 (HEAD -> feat/auth) HEAD@{0}: commit (amend): fix(auth): validate token audience before expiry
9b1d03c HEAD@{1}: commit: fix(auth): valdiate token audience before expiry
```

Notice that `9b1d03c` was not overwritten—it still exists in the reflog—while `feat/auth` now points to `e4f8a12`.

### Adding Forgotten Changes Without Editing the Message

If you forgot to stage a file or a small fix and want to keep the existing message verbatim, pass `--no-edit`:

```bash
git add src/auth_test.go
git commit --amend --no-edit
```

### Resetting Author Metadata

`git commit --amend` preserves the original `author` name, email, and `AuthorDate` while updating `CommitDate` and `committer`. If you amended someone else's commit or fixed your `user.email` config and want to update the author fields as well:

```bash
git commit --amend --reset-author --no-edit
```

> [!WARNING]
> Only pass `--reset-author` when you actually intend to claim authorship or refresh the author timestamp. Never strip another contributor's authorship from shared commits.

## Amending Older Commits (Before `HEAD`)

`git commit --amend` only operates on `HEAD`. To fix the message of an older unpushed commit (for example, 3 commits back), use interactive rebase with `reword` (short form `r`):

```bash
git rebase -i HEAD~3
```

In the editor that opens, change `pick` to `reword` on the target commit(s):

```text
reword 1a2b3c4 feat: add retry backoff
pick   5d6e7f8 test: cover jitter calculation
pick   9a0b1c2 docs: document retry env vars
```

Save and close the rebase todo list. Git pauses at `1a2b3c4`, opens your editor for the new message, and then automatically replays `5d6e7f8` and `9a0b1c2` on top with new commit hashes.

> [!NOTE]
> Every commit *after* the reworded commit receives a new hash because its `parent` pointer changed. For a step-by-step walkthrough, see [Hands-On: Amend](05-hands-on-amend.md).

## Pushing an Amended Commit Safely

If you already pushed the original commit to a personal feature branch on a remote, a standard `git push` will be rejected as a non-fast-forward update:

```text
! [rejected]        feat/auth -> feat/auth (non-fast-forward)
```

Use `--force-with-lease` (never bare `--force`) to update the remote branch safely:

```bash
git push --force-with-lease
```

`--force-with-lease` checks that the remote branch still points to the exact commit hash you last fetched. If a teammate or CI bot pushed a new commit to that branch in the meantime, `--force-with-lease` aborts instead of silently overwriting their work.

> [!CAUTION]
> Never amend or rebase commits that have already been merged into shared branches like `main` or `release/*`. If a bad message or commit is already on `main`, leave it in history—or use [Git Notes](13-git-notes.md) to attach an annotation without rewriting commit hashes.

## Recovering from a Bad Amend

If `git commit --amend` went wrong—for example, you accidentally included unwanted staged files or deleted the message body—recover the pre-amend commit from `git reflog`:

```bash
# Find the commit hash before the amend (typically HEAD@{1})
git reflog -n 5

# Reset the branch pointer back to the pre-amend commit
git reset --soft HEAD@{1}
```

Using `--soft` restores `HEAD` to the original commit while keeping any working-tree or index state intact so you can try again cleanly.
