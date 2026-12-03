---
title: Theory
---

# Theory: Cherry-Pick and Revert are Patches with New Hashes

Git stores every commit as an immutable snapshot of the entire repository tree, not as a list of diffs. Yet `git cherry-pick` and `git revert` behave as if they move or undo individual changesets. Both commands work by computing a three-way merge between snapshots and recording the result as a brand-new commit with a new object hash.

## `cherry-pick` Is a Three-Way Merge

When you run `git cherry-pick C` while on `HEAD`, Git does not simply extract `git diff C~1 C` and run `patch`. Textual `patch` fails whenever surrounding lines shift or a file was renamed on the target branch.

Instead, Git runs its merge engine (`ort` in modern Git) with three specific trees:

| Role | Commit Used | Meaning |
| :--- | :--- | :--- |
| **Base** | `C~1` | State immediately before commit `C` |
| **Ours** | `HEAD` | Current branch where you are applying the change |
| **Theirs** | `C` | State immediately after commit `C` |

Because `C` and `C~1` differ only by the changes introduced in `C`, merging `Theirs` into `Ours` relative to `Base` applies the exact delta of `C` onto `HEAD`—while automatically tracking file renames and resolving non-overlapping edits in the same file. If `HEAD` and `C` both modified the same lines differently, Git stops and writes standard conflict markers (`<<<<<<<`, `=======`, `>>>>>>>`).

## `revert` Is the Exact Inverse Three-Way Merge

`git revert C` uses the same three-way merge engine, but swaps `Base` and `Theirs`:

| Role | Commit Used | Meaning |
| :--- | :--- | :--- |
| **Base** | `C` | State *with* the unwanted commit |
| **Ours** | `HEAD` | Current branch state |
| **Theirs** | `C~1` | State *before* the unwanted commit |

By treating `C` as the common ancestor and `C~1` as the target state, the merge engine computes the inverse delta of `C` and applies it to `HEAD`. Unlike `git reset`, `git revert` never removes commits from the DAG; it appends a new commit whose tree undoes the earlier change.

> [!IMPORTANT]
> Because `revert` is a three-way merge onto `HEAD`, reverting an old commit can produce merge conflicts if later commits modified the same lines. Git is not deleting a commit from history—it is merging an inverse patch into the present state of the repository.

## Why Hashes Always Change

Even if you cherry-pick a commit onto a tree that happens to produce the exact same file contents (the exact same root `tree` hash), the resulting commit has a **different SHA-1/SHA-256 commit hash**. A Git commit object hashes four fields together:

1. `tree` — root directory snapshot hash
2. `parent` — hash of the parent commit(s) (`HEAD`, not `C~1`)
3. `author` — original author name, email, and timestamp (preserved by `cherry-pick`)
4. `committer` — your name, email, and the *current* timestamp (updated on `cherry-pick` and `revert`)

Changing `parent` or `committer` guarantees a new commit hash.

## Duplicate Commits and `git patch-id`

Once you cherry-pick commit `C` onto `main` as `C'`, both `C` and `C'` exist in the repository with different hashes. To avoid re-applying `C` later during a `git rebase` or to audit which fixes are already backported, Git compares commits by their **patch ID** (`git patch-id`): a hash of the diff introduced by a commit after stripping line numbers and whitespace context.

```bash
git log --cherry-pick --oneline --left-right main...feature
```

- `--left-right` prefixes commits with `<` (on `main`) or `>` (on `feature`).
- `--cherry-pick` omits any pair of commits whose patch IDs match.
- `git cherry -v main feature` prints `- <sha>` for commits already present on `main` (by patch ID) and `+ <sha>` for commits not yet applied.

> [!WARNING]
> Patch-ID matching is exact. If you had to resolve a conflict while cherry-picking `C`, or if you amended `C'` with an extra tweak, `C` and `C'` will have different patch IDs and `git cherry` will still report `+` for `C`.

## Choosing Between `cherry-pick`, `revert`, `rebase`, and `reset`

| Operation | Rewrites History? | Safe on Shared Branches? | Effect on Commit Graph |
| :--- | :--- | :--- | :--- |
| `git cherry-pick` | No (appends new commit) | Yes | Duplicates delta with a new hash |
| `git revert` | No (appends new commit) | Yes | Appends inverse delta; preserves audit trail |
| `git rebase` | Yes (replaces branch commits) | No (unless coordinated with `--force-with-lease`) | Moves/rewrites a commit series onto a new base |
| `git reset` | Yes (moves branch ref backward) | No | Discards commits from branch reachability |

## Related Chapters

- [Cherry-Pick: Moving Commits Surgically](01-cherry-pick.md)
- [`git revert` and Unmerging Changes](03-revert-and-unmerge.md)
- [Restore vs Reset vs Revert](../02-reset-restore-checkout/02-restore-vs-reset-vs-revert.md)
