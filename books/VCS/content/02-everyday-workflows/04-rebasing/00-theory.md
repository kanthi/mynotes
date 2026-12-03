---
title: Theory
---

# Theory: Rebase Copies Commits; It Does Not Slide Them

Git commit objects are immutable: a commit's hash is the cryptographic digest of its tree, parent commit hash(es), author, committer, timestamps, and message. Because you cannot mutate a commit's parent pointer without changing its hash, `git rebase` never "moves" or "slides" existing commits. Instead, it **replays** a sequence of commits onto a new base, creating brand-new commit objects with new parent pointers and new hashes, and then points the branch reference at the final new commit.

## What `git rebase` Actually Executes

Consider a repository where `feature` branched off `main` at `B`, and both branches have advanced:

```text
Before git rebase main (while on feature):

      F1 --- F2     (feature)
     /
A -- B -- C -- D    (main)
```

Running `git rebase main` performs four deterministic steps:

1. **Compute the commit range**: Git finds the commits reachable from `feature` and not from `main` (`main..feature`, excluding merge commits unless `--rebase-merges` is passed): `[F1, F2]`.
2. **Detach `HEAD` onto the target**: Git checks out `D` (`main`) in detached `HEAD` state.
3. **Replay each commit as a 3-way merge**:
   - Apply the diff of `F1` (relative to its parent `B`) onto `D`, creating a **new commit `F1'`** whose parent is `D`.
   - Apply the diff of `F2` (relative to its parent `F1`) onto `F1'`, creating a **new commit `F2'`** whose parent is `F1'`.
4. **Update the branch ref**: Git moves `refs/heads/feature` from `F2` to `F2'` and reattaches `HEAD` to `feature`.

```text
After git rebase main:

      F1 --- F2            (unreachable from branches; preserved in reflog)
     /
A -- B -- C -- D           (main)
                \
                 F1' -- F2' (feature)
```

`F1'` and `F2'` have the same author metadata and commit messages as `F1` and `F2`, but different parent hashes, different committer timestamps, and therefore **different commit hashes**. `F1` and `F2` remain intact in `.git/objects` until `git gc` expires them from the reflog.

## Consequences of Commit Copying

Understanding that rebase copies commits onto a detached `HEAD` explains four behaviors that otherwise look surprising:

### 1. Why `ours` and `theirs` Invert During a Rebase Conflict

At step 2, `HEAD` is detached at `D` (`main`), and Git is applying `F1` onto it. Therefore, during a conflict in step 3:

- **Stage 2 (`ours`)** is `main` (`D` or `F1'`).
- **Stage 3 (`theirs`)** is your replayed commit (`F1`).

See [ours, theirs, and renames during a conflict](../03-branching-and-merging/08-ours-theirs-and-renames.md) for the exact index stages and resolution commands.

### 2. Why Conflicts Can Repeat Across Commits

Because `git rebase` replays `F1`, `F2`, `F3` one commit at a time, if `F1` conflicts with `D` on `config.yaml` and `F2` also modifies `config.yaml`, resolving `F1'` does not automatically resolve `F2'` if `F2` touches the same region. Enabling `rerere.enabled = true` (see [rerere: reuse recorded conflict resolutions](../03-branching-and-merging/11-rerere.md)) records your resolution so repeated rebases do not repeat the same manual work.

### 3. Why Rebasing Shared History Breaks Collaborators

If you already pushed `F1` and `F2` to `origin/feature` and a teammate based `teammate-work` on `F2`, rebasing `feature` onto `main` creates `F1'` and `F2'`. Your teammate's repository still points at `F2`. When they pull, Git sees two diverged histories (`F1 -> F2` vs. `D -> F1' -> F2'`) containing identical patches under different hashes, resulting in duplicate commits or conflicts.

> [!IMPORTANT]
> Never rebase commits that other developers have already pulled and built upon unless the team explicitly coordinates a force-push and `git pull --rebase` recovery.

### 4. Why `--force-with-lease` Is Required After Rebasing a Pushed Branch

Because `F2'` is not a descendant of `F2`, `git push origin feature` is rejected as non-fast-forward. Always use `--force-with-lease` (never bare `--force`):

```bash
git push --force-with-lease origin feature
```

`--force-with-lease` aborts if `origin/feature` advanced on the server since your last `git fetch` (for example, if CI or a teammate pushed a commit to your PR branch), preventing silent overwrites.

## Recovery: Undoing a Rebase

Because `F1` and `F2` were never deleted, undoing a completed rebase is a single pointer reset using `ORIG_HEAD` (which Git sets to `F2` right before moving `feature`):

```bash
git reset --hard ORIG_HEAD
```

If you ran another command after the rebase and `ORIG_HEAD` was overwritten, locate the pre-rebase tip in `git reflog`:

```bash
git reflog show feature
# <sha-of-F2> feature@{1}: rebase (start): checkout main
git reset --hard feature@{1}
```

## Failure Modes

- **Dropping empty commits vs. keeping intentional markers**: By default, if a commit's changes are already present in `<upstream>`, `git rebase` drops the commit (`--empty=drop`). Use `--empty=keep` if you rely on empty commits as CI triggers or milestones.
- **Flattening branch-local merge commits**: Standard `git rebase` linearizes history by dropping merge commits in `main..feature`. If `feature` intentionally contains merge commits you want preserved, pass `--rebase-merges`.
- **Rebasing across `--root`**: Rebasing without an upstream (`git rebase -i --root`) rewrites every commit from the initial root commit, changing every hash in the entire branch. Never run `--root` on a shared repository without full team coordination.
