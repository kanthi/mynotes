---
title: Merge Types
---

# Merge Types: Fast-Forward, Recursive, and Octopus

`git merge` is not a single algorithm. Depending on the graph topology between the current `HEAD` and the target commit(s), Git selects a fast-forward pointer update, a two-parent merge strategy (`ort` or the legacy `recursive`), an `octopus` multi-head merge, or `ours`. Understanding which mechanism runs—and which flags override it—gives you exact control over repository history.

## Topology Determines the Merge Type

| Merge Type | Parents | Condition | Default Trigger |
| :--- | :--- | :--- | :--- |
| Fast-forward | 1 (no new commit) | `HEAD` is an ancestor of target | `git merge <branch>` |
| No-fast-forward (`--no-ff`) | 2 | Always creates a merge commit | `git merge --no-ff <branch>` |
| `ort` (default 3-way) | 2 | Diverged branches, 1 target | `git merge <branch>` |
| `recursive` (legacy 3-way) | 2 | Explicit `-s recursive` (Git < 2.34 default) | `git merge -s recursive <branch>` |
| `octopus` | 3 or more | Multiple branches merged at once | `git merge b1 b2 b3` |
| `ours` | 2 | Discard target tree, keep `HEAD` tree | `git merge -s ours <branch>` |
| `--squash` | 1 (staged only) | Collapse branch into staged changes | `git merge --squash <branch>` |

## Fast-Forward vs. Explicit Merge Commit (`--no-ff`)

When `main` has not advanced since `feat/metrics` branched off, `main` is a direct ancestor of `feat/metrics`. By default, `git merge feat/metrics` performs a **fast-forward**: it moves `refs/heads/main` to point to the tip of `feat/metrics` without creating a merge commit.

```text
Before:
A <--- B (main)
        \
         C <--- D (feat/metrics)

Fast-forward (git merge feat/metrics):
A <--- B <--- C <--- D (main, feat/metrics)

Explicit merge (git merge --no-ff feat/metrics):
A <--- B <----------- M (main)
        \            /
         C <--- D --/   (feat/metrics)
```

Use `--no-ff` when you want `main` to preserve the grouping of commits belonging to a feature or pull request, making `git revert -m 1 <M>` revert the entire feature in one commit. Use `--ff-only` when you want Git to refuse any merge that is not a fast-forward.

## Two-Branch Three-Way Strategies: `ort` and `recursive`

When branches have diverged, Git invokes a three-way merge strategy. Since Git 2.34, **`ort`** ("Ostensibly Recursive's Twin") is the default strategy, replacing `recursive`.

### Why `ort` Replaced `recursive`

Both `ort` and `recursive` handle **criss-cross merges**—cases where two branches share multiple equally close common ancestors—by recursively merging the common ancestors into a virtual merge base before computing the final three-way merge. However, `ort` fixes critical performance and correctness issues in `recursive`:

- **Speed and memory**: `ort` operates directly on tree objects in memory without touching the working tree during intermediate virtual merges, making large merges (especially rebases and cherry-picks, which also use `ort`) orders of magnitude faster.
- **Rename detection**: `ort` performs directory rename detection cleanly and avoids edge-case bugs where `recursive` created false conflicts or silently dropped files across nested renames.
- **Merge-tree support**: `ort` powers `git merge-tree --write-tree`, enabling server-side platforms (GitHub, GitLab, Gitea) to compute merges and detect conflicts without checking out a working tree.

> [!NOTE]
> The strategy options `-X ours` and `-X theirs` (note the `-X` flag, which passes an option to `ort`) resolve *conflicting hunks only* in favor of `HEAD` or the merged branch, while still taking non-conflicting changes from both sides. Do not confuse `-X ours` with `-s ours`.

## Multi-Branch `octopus` Merges

Passing two or more branch names to `git merge` automatically selects the `octopus` strategy:

```bash
git switch integration
git merge feat/logging feat/metrics feat/tracing
```

This creates a single commit with four parents (`integration` plus the three feature tips):

```text
   /-- feat/logging --\
--*--- feat/metrics ---*-- M (integration, 4 parents)
   \-- feat/tracing --/
```

`octopus` is designed for bundling independent, non-conflicting topic branches (a pattern used in Linux kernel subsystem integration). **If any two branches conflict, `octopus` aborts immediately** rather than leaving conflict markers in the working tree, because standard conflict markers (`<<<<<<<`, `=======`, `>>>>>>>`) can represent only two conflicting sides.

## Special Strategies: `-s ours` and `--squash`

### The `ours` Strategy (`-s ours`)

`git merge -s ours legacy-branch` records a two-parent merge commit whose resulting tree is **100% identical to `HEAD`**, completely ignoring every change on `legacy-branch`. This is useful when you want to retire an obsolete branch or mark a divergent release branch as superseded in the DAG so future merges do not re-attempt to pull its commits in.

> [!CAUTION]
> `-s ours` discards every change on the merged branch—even non-conflicting files. Verify you do not want `-X ours` (conflict-only preference) before running `-s ours`.

### Squash Merges (`--squash`)

`git merge --squash feat/cleanup` computes the three-way merge result and stages it in the index, but **does not commit** and **does not record a second parent** in `.git/MERGE_HEAD`. After you run `git commit`, `main` receives a single new commit with one parent. Because no merge link exists in the DAG, keeping `feat/cleanup` alive and merging from it again later will re-evaluate all previous changes and cause repeated conflicts—always delete a branch after squash-merging it.

## Failure Modes

- **Silent wrong strategy**: Passing `-s recursive` on modern Git opts out of `ort` optimizations and triggers legacy rename-handling edge cases. Leave the default strategy (`ort`) active unless reproducing a historical merge.
- **Squash-and-continue**: Continuing to commit on a branch after squash-merging it into `main` breaks three-way merge base tracking. Delete the branch immediately after the squash commit lands.
- **Octopus on overlapping files**: Attempting an `octopus` merge on branches that touch adjacent lines fails cleanly with `Automatic merge failed`; merge them sequentially with `ort` instead.
