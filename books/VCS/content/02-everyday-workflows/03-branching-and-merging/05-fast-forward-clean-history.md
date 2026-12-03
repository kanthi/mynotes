---
title: Fast-Forward for Clean History
---

# Creating a Fast-Forward Merge for a Clean History

A linear commit history—where every commit on `main` has a single parent and passes CI independently—eliminates merge-bubble clutter and makes `git log`, `git bisect`, and `git cherry-pick` predictable. Fast-forward merging achieves that linear history without rewriting `main`, by ensuring a feature branch sits directly on top of `main` before advancing the pointer.

## When Fast-Forward Succeeds vs. Fails

Git can fast-forward `main` to `feat/cache` if and only if `main` is an ancestor of `feat/cache` (`git merge-base --is-ancestor main feat/cache` exits `0`).

```text
Can fast-forward:
A <--- B (main) <--- C <--- D (feat/cache)

Cannot fast-forward (diverged):
A <--- B <--- E (main)
        \
         C <--- D (feat/cache)
```

If `main` has moved to `E`, running `git merge --ff-only feat/cache` aborts immediately with:

```text
fatal: Not possible to fast-forward, aborting.
```

Using `--ff-only` acts as a safety gate: it prevents Git from silently creating an unintended merge commit when `main` has advanced.

## Replaying a Feature Branch to Enable Fast-Forward

To turn a diverged branch into a fast-forwardable one, replay `feat/cache` on top of the latest `origin/main` using `git rebase`, verify tests, and then fast-forward `main`:

```bash
git fetch origin
git switch feat/cache
git rebase origin/main

# Run tests on the rebased tip before integrating
go test ./...

git switch main
git merge --ff-only feat/cache
```

After `git merge --ff-only`, the DAG is strictly linear:

```text
A <--- B <--- E <--- C' <--- D' (main, feat/cache)
```

Note that `C'` and `D'` have new commit hashes because their parent changed from `B` to `E`.

> [!IMPORTANT]
> Never rebase commits that other developers have already pulled and based work on unless the entire team coordinates a force-push (`git push --force-with-lease`). Rebase personal or single-owner feature branches before merging into `main`.

## Configuring `pull.ff` and `merge.ff`

One of the most common sources of accidental merge commits is running `git pull` when your local `main` has unpushed commits and `origin/main` has new commits. Since Git 2.27, Git warns if you have not configured pull reconciliation behavior.

Recommended settings for modern workflows:

```bash
# Refuse non-fast-forward pulls; prevents accidental "Merge branch 'main' of ..." bubbles
git config --global pull.ff only
```

Alternatively, if you prefer `git pull` to automatically replay your local commits on top of upstream:

```bash
git config --global pull.rebase true
```

For `git merge` itself, `merge.ff` accepts three values:

| Setting | Behavior |
| :--- | :--- |
| `true` (default) | Fast-forward when possible; create merge commit if diverged |
| `false` | Equivalent to `--no-ff`; always create a merge commit |
| `only` | Equivalent to `--ff-only`; refuse merge if branches diverged |

Setting `git config --global merge.ff only` enforces linear history locally while still allowing explicit overrides with `git merge --no-ff` when intentionally integrating a release or subsystem branch.

## Fast-Forward vs. `--no-ff` vs. Squash in Production Teams

Different hosting platforms (GitHub, GitLab, Gitea) map these strategies onto pull request merge buttons:

- **Rebase and fast-forward**: Keeps individual atomic commits from the PR in a linear `main` history. Best when developers write clean, bisectable commits and CI validates the rebased tip (e.g., via a merge queue).
- **Squash and merge**: Collapses a messy PR into one commit on `main`. Best when PRs contain many `WIP` or review-fix commits, at the cost of losing granular per-commit blame context.
- **Explicit merge commit (`--no-ff`)**: Preserves both the PR's internal commits and a single merge node on `main` (`git log --first-parent` stays clean). Best when features span multiple logical commits that should remain grouped for `git revert -m 1`.

## Failure Modes

- **Broken intermediate commits after rebase**: If `C'` and `D'` were rebased onto `E` and you only tested `D'`, `C'` might fail to compile on its own, breaking `git bisect`. Use `git rebase -x "go test ./..." origin/main` to run tests at every replayed commit before fast-forwarding `main`.
- **Force-push overwriting teammate work**: Pushing a rebased branch with `git push --force` blindly overwrites remote commits. Always use `git push --force-with-lease`, which aborts if the remote branch advanced unexpectedly.
- **Pulling with dirty `main`**: Running `git pull` with `pull.ff = only` fails cleanly when diverged; inspect with `git log --oneline --graph HEAD..origin/main` before deciding whether to `git rebase origin/main` or `git reset --hard origin/main`.
