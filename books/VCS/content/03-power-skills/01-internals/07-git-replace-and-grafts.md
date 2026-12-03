---
title: 'git replace: Swapping Objects and Grafting History Without Rewriting'
---
# git replace: Swapping Objects and Grafting History Without Rewriting

Every commit in Git encodes the hash of its parent commits, its root tree, and its metadata into its own object ID (OID). Changing a single historical commit—for instance, to attach an archived history from a legacy VCS or fix a corrupted blob—normally forces a cascade of new OIDs for every descendant commit, breaking every tag, branch, and signed commit downstream. `git replace` sidesteps this immutability constraint at lookup time: it stores a local mapping in `refs/replace/<original-oid>` that tells Git to substitute `<replacement-oid>` whenever `<original-oid>` is read, without altering a single existing commit hash.

## How object replacement works

When `git log`, `git show`, `git diff`, or `git checkout` resolves an object ID, Git checks `refs/replace/<oid>` before reading the object database. If a replacement ref exists, Git transparently serves the target object instead.

```text
Normal lookup:
  commit B123... -> parent A987... (original root commit)

With refs/replace/A987... -> C456...:
  commit B123... -> parent A987... --[replaced]--> C456... -> parent D111...
```

Because `B123...` still stores `A987...` inside its raw commit object, no hashes change. The substitution is purely a view-layer overlay controlled by refs.

> [!NOTE]
> The legacy `.git/info/grafts` file—which only supported overriding commit parents—was deprecated and removed in Git 2.18+. `git replace --graft` supersedes it using standard Git refs (`refs/replace/*`), which can be inspected, transferred, and verified with normal plumbing commands.

## Grafting split histories together

The most common production use of `git replace` is stitching a truncated repository (for example, a repo imported with only recent history) onto an archive repository containing older commits.

Suppose your working repository starts at root commit `a1b2c3d` (which has no parents), and you fetch an archive branch `archive/legacy` whose tip `f9e8d7c` represents the state right before `a1b2c3d`:

```bash
# Fetch the archived history into the same object store
git fetch archive-remote main:refs/heads/archive-legacy

# Graft the current root commit onto the archive tip
git replace --graft a1b2c3d f9e8d7c

# Verify the combined history
git log --oneline --graph
```

`git replace --graft <commit> [<parent>...]` creates a new commit object with the exact same tree, author, committer, and message as `<commit>`, but with `<parent>...` as its parent list, and writes `refs/replace/<commit>` pointing to that new commit.

To graft a commit onto *no* parents (artificially truncating history locally without shallow-cloning), omit the parent argument:

```bash
git replace --graft <commit>
```

## Replacing blobs, trees, and commit metadata

`git replace` is not limited to commit parents. You can substitute any object type with another object of the same type (or edit a commit/tag interactively):

```bash
# Replace a broken or oversized blob with a corrected blob
new_blob="$(git hash-object -w ./fixed-config.yaml)"
git replace <old-blob-oid> "$new_blob"

# Interactively edit a commit's message, author, or tree (creates a replacement commit)
git replace --edit <commit-oid>

# List all active replacements with their target types
git replace --list --format=long

# Remove a replacement
git replace -d <original-oid>
```

> [!WARNING]
> Always check that the replacement object has the same Git object type (`blob`, `tree`, `commit`, or `tag`) as the original unless you intentionally want `git fsck` to flag a type mismatch. Replacing a `tree` with a `blob` breaks `git checkout` and `git diff`.

## Bypassing replacements for verification

Because `refs/replace/*` alters what `git log` and `git checkout` display, debugging or security auditing requires viewing the true, unreplaced object graph. Pass `--no-replace-objects` globally before the subcommand, or set `GIT_NO_REPLACE_OBJECTS=1`:

```bash
# Inspect the actual unreplaced commit and history
git --no-replace-objects log --oneline --graph
git --no-replace-objects cat-file -p <original-oid>
```

Any automation that verifies cryptographic signatures or audit trails should run with `--no-replace-objects` so a local replacement ref cannot mask tampered history.

## Sharing replacements vs. making them permanent

By default, `git clone`, `git fetch`, and `git push` ignore `refs/replace/*`. A graft created on your workstation stays local unless you explicitly push and fetch the replace namespace:

```bash
# Push replacement refs to a shared remote
git push origin 'refs/replace/*'

# Fetch replacement refs on another clone
git fetch origin 'refs/replace/*:refs/replace/*'
```

This opt-in sharing is intentional, because replacements introduce three production failure modes:

1. **Broken reachability on partial clones and GC**: If a replacement object is not reachable from a branch or tag other than `refs/replace/*`, pushing only `main` will not push the replacement target. Always keep `refs/replace/*` intact on remotes that host them.
2. **Invalidated GPG/SSH signatures**: When you replace a commit or its parent, any GPG or SSH signature on descendant commits still verifies against the *original* unreplaced bytes, while the replaced view shows different parents or trees. Reviewers using `git log --show-signature` see a valid signature on a commit whose apparent parent changed.
3. **CI/CD and hosting platform divergence**: Most Git hosting web UIs (GitHub, GitLab, Gitea) ignore `refs/replace/*` in their web history views, even if pushed.

When a graft or object fix must become permanent across all clones and hosting platforms, bake the replacements into a true history rewrite using `git-filter-repo` (which honors `refs/replace/*` by default) and coordinate a force-push:

```bash
# Bake all active refs/replace/* into permanent commits (rewrites all downstream OIDs)
git filter-repo --force
```

After `git filter-repo` finishes, all replacement refs are consumed and removed, and every commit downstream carries the new permanent OIDs.
