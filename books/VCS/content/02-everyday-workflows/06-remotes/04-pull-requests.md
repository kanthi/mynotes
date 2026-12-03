---
title: Pull Requests and Code Review
---

# Pull Requests, Code Review, and Handling Conflicts in Teams

A Pull Request (PR) or Merge Request (MR) is a forge-level workflow built on top of Git branches: it proposes integrating a source branch into a target branch, triggers automated CI checks, and provides an anchored diff for peer review before the target branch pointer moves.

## How Forges Represent Pull Requests in Git

Every PR/MR is backed by read-only server refs that any clone can fetch without configuring extra remotes:

| Forge | Head ref (the PR's branch tip) | Merge ref (test merge with target) |
| :--- | :--- | :--- |
| GitHub | `refs/pull/<id>/head` | `refs/pull/<id>/merge` |
| GitLab | `refs/merge-requests/<id>/head` | `refs/merge-requests/<id>/merge` |

To inspect and run tests on PR #42 locally without adding the author's fork:

```bash
git fetch origin pull/42/head:pr-42
git switch pr-42
```

## Structuring Reviewable Pull Requests

Review quality drops sharply as diff size grows. Production engineering teams keep PRs small, focused, and easy to verify:

- **One logical change per PR:** Separate refactors, dependency bumps, and formatting sweeps from behavioral changes.
- **Self-review the diff first:** Run `git diff origin/main...HEAD` before requesting review to catch leftover debug statements, unrelated edits, or missing tests.
- **Document verification:** State what tests or commands ran, any schema or config migrations required, and link tracking issues (`Fixes #123`).

## Handling Conflicts During Review

When `main` advances and introduces conflicting changes while a PR is open, you have two ways to update the PR branch:

### Option A: Rebase onto `origin/main` (Best for Single-Author PRs)

Rebasing replays your PR commits cleanly on top of the latest `origin/main` and keeps history linear:

```bash
git fetch origin
git rebase origin/main
# resolve conflicts, git add <file>, git rebase --continue
git push --force-with-lease --force-if-includes
```

### Option B: Merge `origin/main` into the PR Branch (Best for Multi-Author PRs)

If multiple engineers have commits checked out on the same PR branch, rewriting history forces everyone to reset. Merging `origin/main` preserves all existing commit SHAs and uses a standard fast-forward push:

```bash
git fetch origin
git merge origin/main
# resolve conflicts, git add <file>, git commit
git push
```

> [!TIP]
> Avoid mixing both strategies in the same PR. If your repository uses **Squash and Merge** on the forge, merging `origin/main` into the PR branch during review avoids force-pushing mid-review while still producing a single clean commit on `main`.

## Reviewing Updates Across Force-Pushes with `git range-diff`

When an author rebases a PR and force-pushes, reviewers need to see what changed between **v1** and **v2** of the PR rather than re-reading the entire diff from scratch. If you saved the previous PR tip (or fetched it before the force push), `git range-diff` compares the two commit series side by side:

```bash
git range-diff origin/main..pr-42-v1 origin/main..pr-42-v2
```

`git range-diff` highlights which commits were unchanged (`=`), which had their commit message or diff edited (`!`), and which were added (`+`) or dropped (`-`).

## Merge Strategies and Merge Queues

Forges typically offer three merge strategies when landing a PR:

| Strategy | Graph shape on `main` | Tradeoff |
| :--- | :--- | :--- |
| **Create a merge commit** (`--no-ff`) | Two-parent merge commit | Preserves exact PR commit history and grouping |
| **Squash and merge** | Single commit on `main` | Keeps `main` concise; loses granular PR commits |
| **Rebase and merge** | Linear fast-forward commits | Clean linear log; requires PR commits to be individually buildable |

### Preventing Semantic Conflicts with Merge Queues

Two PRs can pass CI independently against an older `main` commit and still break `main` when both merge—for example, PR A renames a function while PR B adds a new call site using the old name. Modern 2025-2026 repositories enable **merge queues**, where the forge speculatively merges queued PRs in order against the predicted future `main` and runs CI on that combined tree before advancing `main`.

## Failure Modes

- **Blindly choosing `--ours` or `--theirs` during conflict resolution:** During `git rebase`, `--ours` is the **upstream target** (`origin/main`) and `--theirs` is **your PR commit**—the exact opposite of `git merge`. Always inspect the actual conflict markers rather than guessing flags.
- **Force-pushing over a teammate's review fixes:** If a reviewer pushed a suggestion commit directly to your PR branch, running `git rebase` without fetching first will fail under `--force-with-lease` (or drop their commit under `--force`). Always `git fetch` before updating a PR.
- **Squashing a PR branch locally after pushing:** Once a PR is under active review, avoid squashing all commits mid-review unless requested; keep review fixes as separate commits (or `fixup!` commits) until final merge so reviewers can inspect incremental diffs.
