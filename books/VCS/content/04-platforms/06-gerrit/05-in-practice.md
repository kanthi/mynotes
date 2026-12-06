---
title: Gerrit in Practice
---

# Gerrit in Practice

Gerrit replaces the GitHub-style "create a branch, accumulate fixup commits, open a pull request" loop with **patch-set iteration** on individual commits. Instead of pushing to `refs/heads/*`, developers push to Gerrit's virtual `refs/for/<target-branch>` namespace. Each commit pushed becomes (or updates) an independent change tracked by a `Change-Id` trailer in its commit message.

## The `Change-Id` and Patch-Set Loop

Gerrit's `commit-msg` Git hook appends a deterministic `Change-Id: I<40-hex>` footer to every new commit message. When you revise code after review, you do not add a "fix typo" commit on top; you amend the existing commit so its `Change-Id` stays identical and Gerrit records the new commit as **Patch Set 2** of the same change.

```bash
# 1. Install the commit-msg hook once per clone
scp -p -P 29418 alice@gerrit.example.com:hooks/commit-msg .git/hooks/
chmod +x .git/hooks/commit-msg

# 2. Make an atomic commit and push to review
git checkout -b work/auth-timeout origin/main
git add src/auth/session.go
git commit -m "auth: enforce 15m idle timeout on session tokens"
git push origin HEAD:refs/for/main

# 3. After reviewer feedback, edit the file and amend the SAME commit
git add src/auth/session.go
git commit --amend --no-edit
git push origin HEAD:refs/for/main
```

Because `Change-Id` is preserved across `git commit --amend` and `git rebase`, Gerrit automatically links Patch Set 2 to the existing review thread, computes an inter-patch-set diff (Patch Set 1 vs. Patch Set 2), and retains unresolved comments.

> [!WARNING]
> If you forget to install the `commit-msg` hook before committing, `git push origin HEAD:refs/for/main` is rejected by default (`missing Change-Id in message footer`). Never invent a random `Change-Id` by hand; run `git commit --amend --no-edit` after installing the hook so it generates a valid trailer.

## Push Options for Triage and Automation

Gerrit accepts key-value options appended to the `refs/for/<branch>` refspec (using `%`) or passed via Git push options (`-o`). These eliminate extra clicks in the web UI:

| Push Option | Effect |
| :--- | :--- |
| `refs/for/main%topic=auth-v2` | Groups related changes (even across multiple repos) under `auth-v2` |
| `refs/for/main%wip` | Uploads the change in **Work-In-Progress** state without emailing reviewers |
| `refs/for/main%ready` | Marks a WIP change **Ready for Review** |
| `refs/for/main%private` | Restricts visibility to the owner and explicitly added reviewers |
| `refs/for/main%r=bob@example.com,cc=carol@example.com` | Assigns reviewers (`r`) and CC recipients (`cc`) on push |
| `refs/for/main%l=Code-Review+1` | Applies a label vote during upload (when permitted by ACLs) |
| `refs/for/main%publish-comments` | Publishes any saved draft comments alongside the new patch set |

For example, uploading a multi-commit feature in WIP state with a topic:

```bash
git push origin HEAD:refs/for/main%wip,topic=token-rotation
```

## Working with Stacked Changes (Relation Chains)

When a feature naturally splits into three logical commits (`C1` -> `C2` -> `C3`) on top of `origin/main`, pushing `HEAD:refs/for/main` creates three separate Gerrit changes linked in a **Relation Chain**. Reviewers can inspect each small diff independently while CI tests the full stack.

If a reviewer requests changes on `C1` (the bottom of the stack):

```bash
# Rebase interactively to edit C1
git rebase -i origin/main
# Change "pick" to "edit" on C1, save and exit

# Fix C1, amend it, and continue rebasing C2 and C3 onto the updated C1
git add src/auth/types.go
git commit --amend --no-edit
git rebase --continue

# Push the updated stack; Gerrit creates Patch Set 2 for C1, C2, and C3
git push origin HEAD:refs/for/main
```

In the Gerrit UI, **Patch Set 2** of `C2` and `C3` will show only the trivial rebase parent update unless conflicts occurred, keeping reviewer focus on `C1`.

> [!TIP]
> To split one oversized commit into a two-commit stack without losing its `Change-Id`, reset `HEAD~1`, stage and commit the first half with `git commit -c <old-sha>` (reusing the original `Change-Id`), then commit the second half as a fresh commit (which receives a new `Change-Id`).

## Submit Requirements and Code Owners

Modern Gerrit (3.6+) replaces legacy Prolog `rules.pl` files with declarative **Submit Requirements** configured in `refs/meta/config` (`project.config`). A typical production requirement mandates both a `+2` `Code-Review` vote (with no `-2` veto) and a `+1` `Verified` vote from CI:

```ini
# Inside refs/meta/config -> project.config
[submit-requirement "Code-Review"]
  description = At least one +2 from a non-author reviewer and no -2 blocks
  submittableIf = label:Code-Review=MAX,user=non_uploader AND -label:Code-Review=MIN
  canOverrideInChildProjects = true

[submit-requirement "Verified"]
  description = Automated CI pipeline must pass on the latest patch set
  submittableIf = label:Verified=MAX AND -label:Verified=MIN
  canOverrideInChildProjects = true
```

In repositories using the `code-owners` plugin, `OWNERS` files at directory boundaries add a `Code-Owners` submit requirement:

```text
# services/payments/OWNERS
set noparent
alice@example.com
bob@example.com
per-file *.sql=dba-team@example.com
```

`set noparent` prevents parent-directory owners from approving sensitive subdirectories such as `services/payments/` or database migrations.

## Handling Merge Conflicts and Submit Strategies

Gerrit projects select one of several submit strategies in `project.config`:

- **Fast Forward Only**: Zero merge commits; requires the change to be rebased onto the current branch tip before submission.
- **Rebase If Necessary** (most common): Automatically rebases the patch set onto `main` at submit time if no conflicts exist.
- **Merge Always / Merge If Necessary**: Preserves merge commits when parallel changes touch unrelated files.

When a conflicting change lands on `main` first, Gerrit marks your open change as `Merge Conflict`. Resolve it locally by fetching and rebasing:

```bash
git fetch origin main
git rebase origin/main
# Resolve conflicts in your editor, then:
git add <resolved-files>
git rebase --continue
git push origin HEAD:refs/for/main
```

## Common Workflow Pitfalls

| Pitfall | Cause | Prevention |
| :--- | :--- | :--- |
| Two separate Gerrit changes created for one task | Second commit made with `git commit` instead of `git commit --amend` | Always amend when iterating on an existing change |
| `remote: ERROR: prohibited by Gerrit` on push | Pushing directly to `refs/heads/main` instead of `refs/for/main` | Configure `git config remote.origin.push HEAD:refs/for/main` or use `git-review` |
| Accidentally dropping a `Change-Id` during `rebase -i` `squash` | `squash` merges multiple commit messages; `fixup` discards the second message | Keep the intended `Change-Id` line and delete duplicate `Change-Id` lines |
| CI `Verified+1` disappears after a trivial rebase | Gerrit invalidates votes by default when code or parent changes | Configure `copyCondition = changekind:NO_CODE_CHANGE OR changekind:TRIVIAL_REBASE` on the `Verified` or `Code-Review` label in `project.config` |
