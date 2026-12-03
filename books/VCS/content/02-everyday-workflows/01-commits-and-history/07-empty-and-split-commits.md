---
title: Empty and Split Commits
---

# Empty and Split Commits

By default, `git commit` aborts if the staged index tree is identical to `HEAD`'s tree, preventing accidental no-op commits. Conversely, when a single commit bundles multiple unrelated changes, Git provides index-reset and interactive-rebase workflows to split that commit into smaller, independently reviewable units.

## Creating Empty Commits with `--allow-empty`

Pass `--allow-empty` to record a commit whose tree matches its parent's tree:

```bash
git commit --allow-empty -m "ci: trigger release pipeline rebuild"
```

Legitimate production uses for `--allow-empty`:

- **Initial root commit**: Creating an empty root commit (`git commit --allow-empty -m "chore: initialize repository"`) before adding any files allows every subsequent commit—including the first real code commit—to be rebased or split cleanly without special `--root` flags.
- **CI/CD pipeline triggers**: Retriggering a webhook-driven deployment or build after an external credential rotation or runner outage without touching source files.
- **Audit and release markers**: Recording an explicit metadata or sign-off event in branch history when signed tags are not used.

> [!NOTE]
> `git commit --allow-empty-message` is a separate flag that permits a commit with a blank message. Avoid it in production repositories; empty commit messages break changelog generators and `git log --oneline` readability.

## Splitting `HEAD` into Multiple Atomic Commits

When you committed too much into `HEAD` and have not pushed yet, undo only the commit pointer and index while keeping all changes in the working tree:

```bash
# Move HEAD back one commit and reset the index, preserving working-tree files
git reset --mixed HEAD~1
```

If the original commit added **brand-new files**, `git reset --mixed HEAD~1` leaves them untracked (`??`), which `git add -p` ignores. Use `-N` (`--intent-to-add`) so Git tracks their paths in the index without staging their contents yet:

```bash
git reset -N HEAD~1
```

Now stage and commit each logical unit one at a time:

```bash
# 1. Stage only the first logical change interactively
git add -p src/parser.go
git commit -m "fix(parser): handle trailing commas in config"

# 2. Stage and commit the remaining changes
git add -p tests/parser_test.go
git commit -m "test(parser): add trailing comma regression case"
```

Verify each commit compiles and passes tests before moving on, or run the test suite after splitting.

## Splitting an Older Commit in History

To split a commit buried earlier on an unpushed feature branch, start an interactive rebase targeting its parent:

```bash
git rebase -i <commit-sha>^
```

In the editor, change `pick` to `edit` (or `e`) on the commit you want to split, save, and close. Git pauses right after applying that commit. Now reset and re-commit in pieces:

```bash
# 1. Uncommit the target commit while keeping new files visible to add -p
git reset -N HEAD~1

# 2. Create the first atomic commit
git add -p src/auth/
git commit -m "refactor(auth): extract token validator"

# 3. Create the second atomic commit
git add -p src/http/
git commit -m "feat(http): wire token validator middleware"

# 4. Run tests on the split state before continuing
go test ./...

# 5. Replay the remaining branch commits on top
git rebase --continue
```

> [!TIP]
> Add `--exec "go test ./..."` (or your project's test command) to `git rebase -i` so Git automatically runs your test suite after every replayed commit and halts if any intermediate commit breaks the build.

## Preserving Empty Commits During Rebase and Cherry-Pick

By default, `git rebase` drops commits that are already empty or become empty because their changes already exist upstream. In modern Git, `--empty` controls this behavior explicitly:

```bash
# Keep intentionally empty commits during rebase
git rebase --empty=keep main

# Drop commits that become empty (default in rebase)
git rebase --empty=drop main

# Stop and let the user decide (useful when debugging redundant commits)
git rebase --empty=ask main
```

For `git cherry-pick`, pass `--allow-empty` to preserve an empty commit from another branch, or `--keep-redundant-commits` when cherry-picking a commit whose diff is already applied on the target branch.

## Failure Modes

### `git add -p` Skips Newly Added Files After `git reset HEAD~1`

Running `git reset HEAD~1` (without `-N`) removes newly created files from the index, returning them to untracked status. `git add -p` only inspects tracked paths, so those new files silently vanish from the interactive prompt. Run `git add -N <path>` (or `git reset -N HEAD~1` from the start) so new files appear in `git add -p`.

### Intermediate Split Commits Fail to Build

Splitting implementation and tests or splitting a type change from its callers across two commits can leave the first commit in a broken state, breaking future `git bisect` runs. Always run the build/test command at each commit boundary before continuing a rebase.

### Amending Instead of Splitting

If you have already split half the changes into commit A and then accidentally run `git commit --amend` for commit B, you merge them right back together. Use `git status` and `git log -n 2` between steps to confirm you are creating a new commit rather than amending.

For comparing the before-and-after series of commits produced by a split, see [Git range-diff](12-git-range-diff.md).
