---
title: Orphan Branches
---

# Orphan Branches

An orphan branch is a branch whose root commit has zero parent commits, creating an independent commit graph inside the same Git repository. It shares the repository's `.git/objects` store and remotes, but shares no commit ancestry with `main` or any other branch.

## DAG Structure of an Orphan Branch

In a normal repository, every branch traces back to the same initial root commit. An orphan branch introduces a second, disconnected root commit:

```text
main:      A <--- B <--- C  (refs/heads/main)

gh-pages:  X <--- Y         (refs/heads/gh-pages, X has 0 parents)
```

Verify that a branch is truly parentless by checking `git rev-list --max-parents=0`:

```bash
git rev-list --max-parents=0 gh-pages
# Outputs the root commit hash X, distinct from main's root commit A
```

## Creating an Orphan Branch: `switch --orphan` vs. `checkout --orphan`

Use `git switch --orphan` (available since Git 2.23) rather than the legacy `git checkout --orphan`. Their index and working-tree behavior differs sharply:

| Behavior | `git switch --orphan <branch>` | `git checkout --orphan <branch>` |
| --- | --- | --- |
| Index (staging area) | Emptied immediately | Keeps all tracked files from previous `HEAD` staged |
| Tracked working-tree files | Removed from working tree | Left in working tree and staged |
| Untracked / ignored files | Preserved | Preserved |
| Risk of accidental commit | Low | High (commits entire `main` tree if `git rm -rf .` is omitted) |

### Clean Creation with `git switch --orphan`

```bash
git switch --orphan docs-site
# Working tree now contains only untracked/ignored files; index is empty
echo "# Documentation" > README.md
git add README.md
git commit -m "Initialize documentation site root"
```

### Legacy Pattern with `git checkout --orphan`

If working on an older Git client, you must explicitly clear the index and tracked files before committing:

```bash
git checkout --orphan docs-site
git rm -rf .
echo "# Documentation" > README.md
git add README.md
git commit -m "Initialize documentation site root"
```

> [!WARNING]
> Both `git switch --orphan` and `git checkout --orphan` leave **untracked and `.gitignore`-matched files** on disk. If `.env`, `build/`, or `node_modules/` existed in your working directory, they remain present and could be staged if you run `git add -A` without a `.gitignore` on the orphan branch.

## Worktree Isolation for Orphan Branches

Switching your primary working directory to an orphan branch deletes all tracked source files from disk while you are on it, which breaks editor language servers and invalidates build caches. Since Git 2.42, `git worktree add --orphan` creates the orphan branch directly in a separate directory without disturbing `main`:

```bash
# Keep main intact in the current directory; build artifacts go into ../site-dist
git worktree add --orphan -b gh-pages ../site-dist

# Inside ../site-dist, copy built HTML and commit
cp -r ./dist/* ../site-dist/
git -C ../site-dist add -A
git -C ../site-dist commit -m "Publish site build $(git rev-parse --short HEAD)"
git -C ../site-dist push origin gh-pages
```

When finished, remove the linked worktree cleanly:

```bash
git worktree remove ../site-dist
```

## Production Use Cases

1. **Static site & documentation hosting (`gh-pages`)**: Storing compiled HTML/CSS/JS bundles on an orphan branch keeps megabytes of minified assets out of `main`'s history while keeping deployment inside the same repository.
2. **History scrubbing / fresh baseline**: Creating an orphan branch from a clean snapshot lets a team archive an old history under a tag (`archive/v1-history`) and reset `main` to a single-commit baseline without rewriting every historical blob into a new shallow repository.
3. **Out-of-band CI metadata or attestations**: Storing generated coverage badges, SBOMs, or release manifests on a dedicated orphan branch (`ci-artifacts`) avoids triggering source-code CI pipelines on metadata updates.

> [!TIP]
> For large binary build outputs or frequent automated commits, prefer an external artifact store or GitHub Releases over an orphan branch. Every commit on an orphan branch still accumulates packfile objects that every `git clone` downloads unless users pass `--single-branch`.

## Merging or Comparing Unrelated Histories

Because an orphan branch shares no common ancestor (`git merge-base main gh-pages` exits `1` with no output), Git refuses to merge it into another branch by default:

```bash
git merge gh-pages
# fatal: refusing to merge unrelated histories
```

If you intentionally want to combine two disconnected DAGs (for example, importing an orphan branch into a subdirectory or unifying two split histories), pass `--allow-unrelated-histories`:

```bash
git merge --allow-unrelated-histories gh-pages
```

To compare file trees between an orphan branch and `main` without a merge base, use two-dot `git diff` (which compares tip trees directly) rather than three-dot `git diff`:

```bash
git diff main..gh-pages --stat
```

Three-dot `git diff main...gh-pages` fails because no merge base exists.

## Failure Modes

- **Bloat in default clones**: `git clone <url>` fetches all branches under `refs/heads/*`. A 500 MB `gh-pages` orphan branch forces every developer to download 500 MB on clone unless they clone with `--single-branch` or the branch is stored under a custom ref namespace (such as `refs/meta/artifacts`) instead of `refs/heads/`.
- **Missing `.gitignore` on the orphan branch**: Because `.gitignore` is a tracked file on `main`, an empty orphan branch starts without one. Running `git add .` before committing an appropriate `.gitignore` sweeps local caches and credentials into the root commit.
- **Accidental force-push to `main`**: Scripts that switch branches in-place and run `git push -f` can overwrite `main` if `git switch --orphan` failed earlier in the script (for example, due to dirty tracked files) and `set -e` was omitted. Using `git worktree add --orphan` eliminates this hazard.
