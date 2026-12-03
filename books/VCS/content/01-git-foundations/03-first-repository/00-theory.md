---
title: Theory
---

# Theory: The Add/Commit Cycle is the Product

Most beginners treat `git add` as bureaucratic overhead before `git commit`. In practice, the separation between editing, staging, and committing is Git's core design feature: it turns messy, exploratory work in your editor into clean, reviewable, bisect-ready history.

## Why Staging Exists

Software work rarely happens in neat, single-purpose increments. While fixing a bug in a parser, you often spot a typo in a README, add temporary debug logging, and adjust a configuration file. Without a staging area, your only options are:

- Commit everything together into a noisy, tangled change.
- Manually back out unrelated edits, commit, and re-apply them.

Git solves this by placing an explicit **Index** (staging area) between your **Working Tree** and the **Repository History** (`HEAD`). As detailed in [the three-tree architecture](../01-mental-model/03-three-tree-model.md):

1. **Working Tree:** Normal files on disk where your editor, compiler, and test runner operate.
2. **Index (`.git/index`):** A binary manifest describing the exact tree snapshot that the *next* commit will record.
3. **HEAD:** The latest commit on the current branch—an immutable snapshot already recorded in `.git/objects/`.

```text
Working Tree  ──(git add)──▶  Index (.git/index)  ──(git commit)──▶  HEAD (Commit)
  (dirty)                       (curated)                            (immutable)
```

`git add` copies the current contents of selected files (or selected hunks via `git add -p`) into the Index. `git commit` freezes whatever is in the Index into a new commit object and advances the current branch pointer. Files left out of the Index remain safely in your Working Tree for a later commit or disposal.

## Snapshots, Not Patch Chains

Unlike older version control systems that store each revision as a forward or reverse diff relative to the previous version, Git stores every commit as a **complete snapshot** of the entire repository tree:

- Each file version is stored as a **blob** object addressed by the hash of its content.
- Each directory is stored as a **tree** object mapping filenames and permissions to blob and subtree hashes.
- Each **commit** points to one root tree, zero or more parent commits, author/committer metadata, and a commit message.

If you have 5,000 files and edit one line in `config.yaml`, the new commit creates one new blob for `config.yaml`, new tree objects along the path to the root, and one commit object. The other 4,999 files are referenced by their existing blob hashes with zero duplication. Later, Git's packfile machinery compresses similar blobs into deltas on disk transparently, giving you the speed of snapshots with the storage efficiency of deltas. See [Git object types](../01-mental-model/04-object-types.md) for the exact binary layout.

## What `git add` Actually Writes

A crucial consequence of content-addressed storage is that `git add` does work immediately—it does not merely "mark a filename for later":

1. Git reads the file from your Working Tree.
2. Git compresses and writes the file's content as a **blob** in `.git/objects/`.
3. Git updates `.git/index` to point that path to the new blob hash, along with file mode and filesystem `stat` metadata (`mtime`, size, inode) for fast change detection.

Because the Index points to a specific blob hash, editing the file on disk *after* running `git add` does not update the staged snapshot. You have two different versions simultaneously: the older staged blob in the Index and the newer modified file in the Working Tree.

## Why Atomic Commits Matter in Production

Treating the add/commit cycle as a curation step pays off across every downstream Git operation:

- **Code review:** Reviewers can read one logical change at a time instead of untangling formatting, refactoring, and bug fixes in a single 900-line diff.
- **`git bisect`:** Automated binary search across commits to find a regression only works cleanly when each commit builds and passes tests on its own.
- **`git revert` and `git cherry-pick`:** Rolling back a single broken feature or backporting a hotfix to a release branch is trivial when that feature lives in its own coherent commit, and painful when it is mixed with unrelated edits.

## Common Failure Modes

- **Overusing `git commit -a`:** `git commit -a` automatically stages all modified and deleted *tracked* files, bypassing curation. It regularly sweeps in debug `print` statements, temporary config tweaks, and unrelated edits—while silently ignoring brand-new untracked files.
- **Committing stale staged content:** Running `git add app.py`, fixing one more typo in `app.py`, and immediately running `git commit` records the version from `git add`, leaving the typo fix uncommitted in the Working Tree. Always check `git status` before committing.
- **Giant "end-of-day" commits:** Deferring commits until a task is completely finished turns Git into a backup zip tool instead of a development log. Commit each working, testable milestone as you go.
