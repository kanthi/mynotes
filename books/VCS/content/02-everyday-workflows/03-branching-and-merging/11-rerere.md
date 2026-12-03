---
title: 'rerere: reuse recorded conflict resolutions'
---

# rerere: reuse recorded conflict resolutions

`rerere` stands for **reuse recorded resolution**. When enabled, Git fingerprints each conflicted hunk before you resolve it, records your resolution once you finish, and automatically reapplies that exact resolution if the same conflict hunk reappears in a later rebase, merge, or revert.

## How `rerere` Works Internally

`rerere` operates purely on conflict hunk text stored in `.git/rr-cache/`:

1. **Preimage capture**: When `git merge`, `git rebase`, or `git cherry-pick` stops with a content conflict, Git normalizes each conflicted hunk (stripping branch labels from `<<<<<<<`, `=======`, and `>>>>>>>` markers and sorting the two sides canonically so `merge` vs. `rebase` inversion does not matter), hashes the normalized hunk to a 40-character conflict ID, and writes `.git/rr-cache/<conflict-id>/preimage`.
2. **Postimage capture**: When you resolve the conflict and run `git commit` (or `git rebase --continue`, or manually `git rerere`), Git reads the resolved file and saves `.git/rr-cache/<conflict-id>/postimage`.
3. **Replay**: The next time any operation produces a conflict hunk with the same `<conflict-id>`, Git replaces the conflict markers in the working tree with the saved `postimage` and prints `Resolved '<path>' using previous resolution.`

> [!NOTE]
> Because `rerere` normalizes and sorts the two sides of a conflict hunk before hashing, a resolution recorded during `git merge main` is reused during `git rebase main` and vice versa.

## Enabling and Configuring `rerere`

Enable `rerere` globally so every repository benefits immediately:

```bash
git config --global rerere.enabled true
```

By default, when `rerere` resolves a file automatically, it leaves the file **unstaged** in the working tree so you can review the result with `git diff` before running `git add`. If you trust the recorded resolutions and want Git to stage them automatically:

```bash
git config --global rerere.autoUpdate true
```

| Setting | Default | Behavior |
| --- | --- | --- |
| `rerere.enabled` | `false` | Records preimages/postimages and replays matching resolutions into the working tree |
| `rerere.autoUpdate` | `false` | Automatically runs `git add` on files resolved cleanly by `rerere` |
| `gc.rerereResolved` | `60.days` | Retention window before `git gc` prunes unused `postimage` entries |
| `gc.rerereUnresolved` | `15.days` | Retention window before `git gc` prunes unresolved `preimage` entries |

## Inspecting and Managing the Cache

During an active conflict where `rerere` has intervened, inspect what it changed and what still needs manual work:

```bash
# Show paths with recorded preimages (resolved or still conflicted)
git rerere status

# Show the exact diff between the conflict preimage and what rerere applied
git rerere diff

# List paths that still have unresolved conflicts
git rerere remaining
```

### Fixing a Bad Recorded Resolution

If you accidentally resolved a conflict incorrectly and committed it, `rerere` saved that broken `postimage` and will keep reapplying it. Clear the recorded entry for that path while the conflict is active:

```bash
git rerere forget path/to/file.go
```

If you already continued past the conflict and want to wipe the bad resolution, either roll back to before the merge/rebase and re-trigger the conflict to run `git rerere forget <path>`, or remove the matching entry from `.git/rr-cache/`.

To manually prune expired entries outside of normal `git gc`:

```bash
git rerere gc
```

## Practical Workflows Where `rerere` Pays Off

- **Rebasing a multi-commit feature branch repeatedly**: When you abort a rebase (`git rebase --abort`) to fix an earlier commit, or rebase onto `main` daily while waiting for review, `rerere` replays every conflict resolution you already wrote on the first pass.
- **Long-lived integration branches**: Maintaining a `staging` or `release/next` branch that periodically merges `main` and feature branches—if you rebuild `staging` from scratch by resetting and re-merging active branches, `rerere` resolves recurring integration conflicts automatically.
- **`git bisect` with a recurring build fix**: Pairing `rerere` with a temporary conflict resolution lets you replay the same patch across commits cleanly.

## Runnable Verification

Run this script to watch `rerere` record a resolution during a merge, abort, and automatically replay it on a subsequent rebase:

```bash
#!/usr/bin/env bash
set -euo pipefail

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
cd "$TMP"

git init -b main -q
git config user.email "dev@example.com"
git config user.name "Dev"
git config rerere.enabled true

echo "timeout=5s" > config.ini
git add config.ini && git commit -qm "base"

git switch -c feature -q
echo "timeout=15s" > config.ini
git commit -qam "feature: 15s"

git switch main -q
echo "timeout=10s" > config.ini
git commit -qam "main: 10s"

echo "=== First conflict: resolve manually and commit ==="
git switch -c test-merge main -q
git merge feature || true
echo "timeout=30s" > config.ini
git add config.ini
git commit -qm "merge feature with 30s"
# Output during merge included: Recorded preimage for 'config.ini'
# Output during commit included: Recorded resolution for 'config.ini'.

echo "=== Second conflict (rebase): rerere replays automatically ==="
git switch feature -q
git rebase main || true
echo "Working tree content after rerere:"
cat config.ini
git status --short
git rebase --abort
```

On the second conflict, `git rebase` prints `Resolved 'config.ini' using previous resolution.`, and `cat config.ini` prints `timeout=30s` with no conflict markers.

## Failure Modes and Limitations

- **Content conflicts only**: `rerere` only tracks `CONFLICT (content)` hunks. It does not record or replay `modify/delete`, `rename/delete`, `add/add` mode conflicts, or binary file conflicts.
- **Silent semantic bugs with `rerere.autoUpdate true`**: Because `rerere` matches hunk text in isolation, a resolution that was valid yesterday might become semantically wrong if surrounding lines outside the conflict hunk changed. Leaving `rerere.autoUpdate` at `false` forces a quick `git diff` review before staging; if you enable `autoUpdate`, always run your test suite before `git rebase --continue`.
- **Single-machine scope**: `.git/rr-cache` is local to each clone and is not pushed or fetched by `git push` / `git fetch`. Teams that want shared conflict resolutions must explicitly sync `.git/rr-cache` (for example, via a dedicated repository or CI cache), which carries the risk of sharing stale or incorrect resolutions across developers.
