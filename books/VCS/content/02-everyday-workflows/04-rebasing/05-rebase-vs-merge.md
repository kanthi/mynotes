---
title: Rebase vs Merge
---

# The Debate: Rebase vs Merge

Choosing between `git rebase` and `git merge` is a trade-off between **history curation** (a linear, bisectable commit log) and **historical fidelity** (an immutable record of when branches diverged and integrated). Production engineering teams rarely pick one exclusively; instead, they apply each to a specific phase of a branch's lifecycle.

## Engineering Trade-Offs

| Dimension | `git rebase` (Linear) | `git merge --no-ff` (Topological) |
| :--- | :--- | :--- |
| **Commit graph** | Single straight line; easy to read with `git log`. | Braided graph; requires `--first-parent` to view high-level merges. |
| **Commit hashes** | Rewritten on every rebase; unsafe for shared branches. | Original commit hashes and timestamps preserved permanently. |
| **`git bisect`** | Steps cleanly through atomic commits. | Can land inside broken WIP commits on side branches. |
| **`git revert`** | Simple `git revert <sha>` on any commit. | Reverting a feature requires `git revert -m 1 <merge-sha>`. |
| **Conflict resolution** | Per-commit; can repeat across multiple commits. | Single three-way resolution between branch tips. |
| **Auditability** | Loses original branch-off point and merge timestamp. | Explicitly records who merged what and when. |

## Deep Dive: Operational Impact

### Reverting a Merge Commit vs Reverting a Rebased Commit

When a merged pull request breaks production, `git revert -m 1 <merge-sha>` creates a new commit on `main` that undoes the entire feature. However, the original feature branch commits remain in `main`'s ancestry. If the engineer fixes the bug on the same feature branch and merges it again, Git sees the earlier commits as already merged and **silently omits** all the original changes unless you revert the revert commit first.

With rebased linear history (or squash-merged PRs), each feature is either a clean series of commits or a single commit on `main`, avoiding the revert-of-a-revert trap.

### `git bisect` Reliability

`git bisect` assumes every commit on the path between `good` and `bad` compiles and passes basic tests. Merge-heavy workflows often merge branches containing `wip` or `fix build` commits, causing `git bisect` to halt with `git bisect skip` on unbuildable states. Interactive rebasing before integration—verified with `git rebase -i --exec "<test-cmd>"`—guarantees every commit on `main` is bisectable.

## 2025–2026 Production Workflows

Modern teams combine both strategies based on branch visibility:

1. **Private feature branches (Rebase)**: While developing locally or iterating on a solo PR, use `git rebase main` and `git rebase -i` to keep commits atomic, conflict-free, and up to date with `main`.
2. **Stacked branches (`--update-refs`)**: When building dependent PRs (`feat-1` -> `feat-2`), enable `rebase.updateRefs = true` (Git 2.38+) so rebasing `feat-2` onto `main` automatically updates `feat-1` to point to the rewritten commit.
3. **Integration onto `main` (Forge Policy)**:
   - **Rebase-and-merge / Fast-forward**: Keeps `main` 100% linear; best when every PR commit is already polished and tested.
   - **Squash-and-merge**: Collapses an entire PR into one commit on `main`; eliminates WIP noise without requiring developers to rebase interactively.
   - **Explicit merge (`--no-ff`) after local rebase**: Combines a clean linear PR history with an explicit merge commit boundary on `main` (`git log --first-parent` shows one entry per PR).

```bash
# Recommended global defaults for teams that rebase locally
git config --global pull.rebase true
git config --global rebase.autoStash true
git config --global rebase.updateRefs true
```

## Failure Modes to Avoid

- **Reverse-merging `main` into a feature branch repeatedly**: Running `git merge main` into `feature` every morning creates "foxtrot" merge commits. When `feature` is later fast-forwarded or merged back, `--first-parent` history on `main` becomes polluted with individual developer sync merges.
- **Rebasing a shared branch**: If two engineers are committing to `feat/payments`, never rebase it without explicit coordination. Use `git merge` to sync, or split work into separate stacked branches.
- **Continuing work on a squash-merged branch**: If your PR was squash-merged into `main` on the forge, GitHub/GitLab created a brand-new commit on `main` that shares no hash with your local branch. Delete the local branch and create a new one from `main` rather than continuing to commit on the old branch.

For more on merge topologies and stacked workflows, see [Why Rebase](01-why-rebase.md), [Update Refs and Keep Base](10-update-refs-and-keep-base.md), [Merge Types](../03-branching-and-merging/02-merge-types.md), and [Stacked Changes](../10-branching-workflows/07-stacked-changes.md).
