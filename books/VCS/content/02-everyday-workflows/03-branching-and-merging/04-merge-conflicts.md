---
title: Merge Conflicts
---

# Merge Conflicts: In Git and in Teams

A merge conflict is not an error or repository corruption; it is Git pausing a state transition because two branches made incompatible edits to the same region or path and human judgment is required to choose or combine the intent. Both technical configuration (`zdiff3`, `rerere`, `.gitattributes`) and team integration habits determine how painful conflicts become.

## What Happens Inside Git During a Conflict

When `git merge` hits a conflict, Git halts before creating the merge commit and leaves the repository in a **merging state**:

1. **Metadata files in `.git/`**:
   - `.git/MERGE_HEAD` records the commit hash of the incoming branch (`theirs`).
   - `.git/MERGE_MSG` holds the pre-populated merge commit message and the `Conflicts:` list.
   - `.git/MERGE_MODE` records merge flags (such as `no-ff`).
2. **Higher-stage entries in the index**: Normally, every tracked file occupies stage `0` in the index. For a conflicted path, Git removes stage `0` and writes up to three entries:
   - Stage `1`: common ancestor (**base**)
   - Stage `2`: current `HEAD` (**ours**)
   - Stage `3`: incoming branch (**theirs**)
3. **Conflict markers in the working tree**: For text files, Git writes conflict markers into the working copy so you can edit the file directly.

You can inspect the three stages of any conflicted file without opening a GUI:

```bash
git ls-files -u
git show :1:src/config.go   # Base version
git show :2:src/config.go   # Ours (HEAD)
git show :3:src/config.go   # Theirs (MERGE_HEAD)
```

## Reading Conflict Markers: `merge` vs. `diff3` vs. `zdiff3`

By default, Git uses `merge` conflict style, showing only `ours` and `theirs`. That hides *what the base looked like*, forcing you to guess whether a line was added by one side or deleted by the other.

Enabling **`zdiff3`** (zealous `diff3`, available since Git 2.35) adds the common ancestor (`|||||||`) block while stripping common leading/trailing lines from the conflict region:

```bash
git config --global merge.conflictStyle zdiff3
```

With `zdiff3`, a conflict block looks like this:

```text
<<<<<<< HEAD
const maxRetries = 5
=======
const maxRetries = 10
>>>>>>> feat/backoff
```

Wait—if `const maxRetries = 3` was the base, `zdiff3` renders:

```text
<<<<<<< HEAD
const maxRetries = 5
||||||| 9f41a2b
const maxRetries = 3
=======
const maxRetries = 10
>>>>>>> feat/backoff
```

Seeing `const maxRetries = 3` in the middle immediately tells you both branches increased the constant independently, rather than one side reverting an old value.

> [!TIP]
> Set `git config --global merge.conflictStyle zdiff3` on every developer workstation. It eliminates guesswork during rebases, cherry-picks, and merges.

## Conflict Categories Beyond Text Overlaps

Not all conflicts produce `<<<<<<<` markers inside a file:

- **Modify/delete**: One branch edited `auth.go` while the other deleted it. Stage `1` and either stage `2` or `3` exist in the index. Resolve with `git add auth.go` (keep) or `git rm auth.go` (delete).
- **Add/add**: Both branches independently created a new file at the exact same path with different contents. Stage `1` is absent; stages `2` and `3` hold the two versions.
- **Binary conflict**: Git cannot line-merge binary blobs (images, PDFs, `.pb` files). It leaves your `HEAD` version in the working tree and prints `warning: Cannot merge binary files`. Choose explicitly with `git checkout --ours asset.png` or `git checkout --theirs asset.png`, then `git add asset.png`.
- **Symlink/submodule conflict**: Submodule pointer conflicts appear as differing commit hashes in stages `1`, `2`, and `3`—resolve by checking out the desired commit inside the submodule and running `git add <submodule-path>`.

## Automating Repeated Resolutions with `rerere`

When you maintain long-lived release branches or repeatedly rebase a stacked PR, you often resolve the exact same conflict multiple times. **`rerere`** ("Reuse Recorded Resolution") caches the conflict signature and your resolution:

```bash
git config --global rerere.enabled true
git config --global rerere.autoUpdate true
```

Once enabled, the first time you resolve a conflict and commit, Git records the pre-image and post-image in `.git/rr-cache/`. The next time an identical conflict appears, Git applies your previous resolution automatically (`rerere.autoUpdate true` also stages it; verify the diff with `git diff --cached` before committing).

## Customizing Merge Drivers in `.gitattributes`

Generated files (lockfiles, changelogs, version manifests) cause chronic, noisy conflicts. `.gitattributes` lets you assign specialized merge drivers per path pattern:

```text
# Keep local branch version during merge (requires merge.ours.driver config)
CHANGELOG.md merge=ours

# Always treat lockfiles as binary so Git never inserts conflict markers
package-lock.json binary
pnpm-lock.yaml binary
```

For `merge=ours` in `.gitattributes` to work, define the driver in Git config:

```bash
git config merge.ours.driver true
```

For lockfiles, never manually edit conflict markers—accept one side (`git checkout --theirs package-lock.json`) and regenerate with your package manager (`npm install --package-lock-only`), then stage the regenerated file.

## Team Practices That Shrink Conflict Surface

1. **Short-lived branches**: Branches merged within 1–2 days rarely drift far from `main`. Long-lived feature branches accumulate structural divergence (renamed packages, moved files) that turns trivial edits into multi-file conflicts.
2. **Small, vertical pull requests**: Splitting a 2,000-line PR into four 500-line PRs behind feature flags reduces the blast radius of every merge and makes conflicts local and obvious.
3. **Separate formatting from logic**: Never mix a codebase-wide formatter run (`gofmt`, `prettier`, `ruff format`) with behavioral changes. Land formatting in its own dedicated commit, and list that commit hash in `.git-blame-ignore-revs`.
4. **Trunk-based integration**: Merging or rebasing against `origin/main` daily surfaces conflicts early while context is fresh, rather than at the end of a two-week sprint.

## Aborting Safely

If a merge goes sideways or you realize you started from the wrong branch, return to the exact pre-merge state:

```bash
git merge --abort
```

> [!WARNING]
> Only run `git merge --abort` if you had a clean working tree before starting the merge. If you forced a merge over dirty files, `--abort` may fail to reconstruct pre-merge unstaged edits. Always verify `git status` is clean before running `git merge`.
