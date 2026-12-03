---
title: update-refs and keep-base
---

# update-refs and keep-base

Stacked pull requests and long-lived feature branches expose two recurring friction points in `git rebase`: keeping dependent branch pointers synchronized when rebasing the top of a stack, and rewriting commits relative to their fork point without pulling in new upstream changes. Modern Git addresses these directly with `--update-refs` and `--keep-base`.

## Updating Stacked Branches with `--update-refs`

When you build a stack of dependent branches—`feat-a` branched from `main`, `feat-b` branched from `feat-a`, and `feat-c` branched from `feat-b`—the commits form a single linear chain:

```text
main (M0) --- A1 --- A2 (feat-a) --- B1 (feat-b) --- C1 (feat-c)
```

If `main` advances to `M1` and you run a standard `git rebase main` from `feat-c`, Git replays `A1..C1` onto `M1` and moves only `feat-c`. Both `feat-a` and `feat-b` remain pointing at the old, now-orphaned commits (`A2` and `B1`), forcing you to manually reset each branch pointer with `git branch -f` or run separate `git rebase --onto` commands.

### How `--update-refs` Works

Added in Git 2.38, `--update-refs` inspects the commit range being rebased for any local branch refs (`refs/heads/*`) that point to intermediate commits. Git records those branches and inserts `update-ref` instructions into the rebase todo list:

```text
pick a111111 A1
pick a222222 A2
update-ref refs/heads/feat-a

pick b111111 B1
update-ref refs/heads/feat-b

pick c111111 C1
```

When the rebase completes, Git updates `feat-a`, `feat-b`, and `feat-c` together so the entire stack sits cleanly on `M1`:

```text
main (M0) --- M1 (main) --- A1' --- A2' (feat-a) --- B1' (feat-b) --- C1' (feat-c)
```

You can enable this behavior by default in your global configuration:

```bash
git config --global rebase.updateRefs true
```

When `rebase.updateRefs` is `true`, you can still opt out for a single rebase with `--no-update-refs`.

### Runnable Example: Rebasing a Three-Branch Stack

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -b main
git config user.name "Dev"
git config user.email "dev@example.com"

echo "base" > app.txt
git add app.txt
git commit -m "M0: base"

git switch -c feat-a
echo "a" > a.txt
git add a.txt
git commit -m "A1: add a"

git switch -c feat-b
echo "b" > b.txt
git add b.txt
git commit -m "B1: add b"

git switch -c feat-c
echo "c" > c.txt
git add c.txt
git commit -m "C1: add c"

# Advance main
git switch main
echo "main-update" >> app.txt
git commit -am "M1: upstream change"

# Rebase the top of the stack with --update-refs
git switch feat-c
git rebase --update-refs main

echo "=== Updated stack topology ==="
git log --oneline --decorate --graph --all
```

Every branch in the stack (`feat-a`, `feat-b`, `feat-c`) now points to its corresponding rebased commit on top of `M1`.

### Failure Modes of `--update-refs`

- **Checked-out branch in another worktree:** If `feat-a` is currently checked out in a linked `git worktree`, Git refuses to update `refs/heads/feat-a` during the rebase and aborts before moving refs, preventing worktree index corruption. Detach `HEAD` or switch branches in the other worktree first.
- **Remote-tracking branches stay stale:** `--update-refs` updates local `refs/heads/*` only. After rebasing a stack, push all updated branches safely using `--force-with-lease`:

```bash
git push --force-with-lease origin feat-a feat-b feat-c
```

- **Aborted rebases:** If you run `git rebase --abort`, none of the `update-ref` entries are applied; all stacked branches remain at their original commits.

> [!TIP]
> If you drop or squash a commit that a stacked branch points to during an interactive rebase, inspect the `update-ref` line in `git-rebase-todo` to make sure it sits right after the commit where that branch should land.

## Rebasing in Place with `--keep-base`

Normally, `git rebase <upstream>` replays your commits onto the *current tip* of `<upstream>`. If `<upstream>` has moved forward significantly, rebasing onto it pulls in new code and can trigger merge conflicts—even when all you wanted was to squash `fixup!` commits, reword messages, or run `--exec` checks on your own branch.

`git rebase --keep-base <upstream>` (introduced in Git 2.24) replays your commits onto the **merge-base** of `<upstream>` and `HEAD`, rather than `<upstream>`'s tip.

```text
Before:
  M0 --- M1 --- M2 (main)
   \
    F1 --- F2 --- F3 (feature)

git rebase -i --keep-base main:
  M0 --- M1 --- M2 (main)
   \
    F1' --- F2' (feature)   <-- rebased onto M0, not M2
```

Under the hood, `git rebase --keep-base <upstream>` is equivalent to:

```bash
git rebase --onto "$(git merge-base <upstream> HEAD)" "$(git merge-base <upstream> HEAD)"
```

### When `--keep-base` Beats Standard Rebase

1. **Pre-review cleanup without conflict noise:** Squash typos and reorder commits while keeping the exact base commit that CI already tested.
2. **Minimizing PR diff churn for reviewers:** Reviewers comparing revisions in a forge UI (or via `git range-diff`) see only your edits, without unrelated upstream changes mixed into the new commit hashes.
3. **Resolving criss-cross merge bases:** Unlike manually running `$(git merge-base main HEAD)`, which can emit multiple commits in complex histories, `--keep-base` handles base selection cleanly inside Git's sequencer.

### Runnable Example: Squashing Without Pulling Conflicting Upstream Changes

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -b main
git config user.name "Dev"
git config user.email "dev@example.com"

printf "line1\nline2\n" > file.txt
git add file.txt
git commit -m "M0: initial"

git switch -c feature
sed -i 's/line1/feature-line1/' file.txt
git commit -am "feat: change line1"
git commit --allow-empty -m "fixup! feat: change line1"

# main modifies the same area, which would conflict on a full rebase
git switch main
sed -i 's/line1/main-line1/' file.txt
git commit -am "M1: conflicting main edit"

git switch feature
GIT_SEQUENCE_EDITOR=true git rebase -i --autosquash --keep-base main

echo "=== Feature cleaned up on M0 with zero conflicts ==="
git log --oneline --graph --all
```

> [!NOTE]
> `--keep-base` cannot be combined with `--onto` because `--keep-base` itself sets the `--onto` target to the merge-base.

## Combining `--keep-base` and `--update-refs`

You can pass both flags together to clean up an entire stack of branches in place without advancing the stack onto `main` yet:

```bash
git rebase -i --autosquash --keep-base --update-refs origin/main
```

This is particularly effective when addressing review comments across a multi-PR stack: you fold fixups into `feat-a` and `feat-b`, update every branch pointer in the stack, and avoid introducing unrelated upstream conflicts until you are ready to sync with `origin/main`.

## Related Chapters

- [Rebase Onto](07-rebase-onto.md)
- [Autosquash and Fixup](08-autosquash-and-fixup.md)
- [Interactive Rebase from the Merge-Base](11-rebase-interactive-from-merge-base.md)
- [Stacked Changes](../10-branching-workflows/07-stacked-changes.md)
