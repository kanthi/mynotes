---
title: Pickaxe and --follow
---

# Pickaxe and --follow

`git blame` answers who last touched a surviving line; it cannot tell you when a line was deleted, or trace a file's history before it was renamed. Git solves those two problems with **pickaxe search** (`-S` and `-G` on `git log`) and **single-path rename tracking** (`git log --follow`).

## Pickaxe search: `-S` versus `-G`

The pickaxe flags filter commits by inspecting the content changes introduced in each commit, rather than commit messages or file paths. Although `-S` and `-G` look similar, they ask fundamentally different questions.

| Option | Input inspected | Match condition | Speed |
| :--- | :--- | :--- | :--- |
| `-S <string>` | Pre-image and post-image file blobs | Occurrence count of `<string>` differs between parent and child | Fast (skips full diff generation when counts match) |
| `-G <regex>` | Generated unified diff lines (`+` / `-`) | Any added or deleted line in the patch matches `<regex>` | Slower (must compute the line diff for every commit) |

### When `-S` finds what you want

Use `-S` when you want to find the commit that *introduced* or *removed* an identifier, error message, or feature flag:

```bash
# Find commits that added or removed the exact token ENABLE_FAST_PATH
git log -S "ENABLE_FAST_PATH" -p

# Treat the -S pattern as a regular expression instead of a literal string
git log -S "ENABLE_.*_PATH" --pickaxe-regex -p
```

Because `-S` compares total occurrence counts between parent and child, it automatically ignores commits that merely *move* a block of lines from one part of a file to another without changing the count.

### When `-S` misses a change and `-G` catches it

If a commit modifies a line in place—for example, changing `timeout = 30` to `timeout = 60`—the string `timeout` appears once before the commit and once after the commit. Because the count did not change (`1 == 1`), `git log -S "timeout"` **skips that commit completely**.

`git log -G` inspects the diff hunks themselves and matches any commit where a `+` or `-` line matches the regex:

```bash
# Find every commit where a line containing "timeout" was added, deleted, or modified
git log -G "timeout" -p
```

> [!TIP]
> Add `--pickaxe-all` when you want `git log -S` or `-G` to show *all* files changed in a matching commit, not just the file that matched the search term.

## Tracking a file across renames with `--follow`

Git does not record file renames in commit objects. Each commit stores a snapshot tree, and rename detection happens dynamically at query time by comparing deleted and added blobs for content similarity.

By default, `git log -- src/billing/tax.py` stops at the commit where `src/billing/tax.py` first appeared under that exact path. Adding `--follow` instructs Git to detect renames backward through history and continue following the previous path:

```bash
# Follow a single file across renames and print patches
git log --follow -p -- src/billing/tax.py

# Compact summary showing the old and new path names at each rename
git log --follow --stat -- src/billing/tax.py
```

### Tuning rename similarity

Git's rename detector defaults to a 50% similarity threshold (`-M50%`). If a file was both renamed *and* heavily rewritten in the same commit, `--follow` may stop at that commit because the old and new blobs fall below 50% similarity. Lower the threshold with `-M`:

```bash
# Follow renames even if only 25% of the file content survived
git log --follow -M25% --stat -- src/billing/tax.py
```

## Runnable example: `-S` vs `-G` and `--follow`

Run this script to see `-S` skip an in-place modification that `-G` catches, and to observe `--follow` tracing a file across a rename:

```bash
#!/usr/bin/env bash
set -euo pipefail

repo=$(mktemp -d)
cd "$repo"
git init -q

cat <<'EOF' > config.py
TIMEOUT = 30
RETRIES = 3
EOF
git add config.py
git commit -q -m "Initial config"

# Rename config.py -> settings.py and edit TIMEOUT in place
git mv config.py settings.py
sed -i 's/TIMEOUT = 30/TIMEOUT = 60/' settings.py
git add settings.py
git commit -q -m "Rename to settings.py and bump timeout"

echo "=== -S TIMEOUT (misses the in-place edit) ==="
git log -S "TIMEOUT" --oneline

echo "=== -G TIMEOUT (catches both creation and edit) ==="
git log -G "TIMEOUT" --oneline

echo "=== Without --follow (stops at rename) ==="
git log --oneline -- settings.py

echo "=== With --follow (traces back to config.py) ==="
git log --follow --oneline -- settings.py

rm -rf "$repo"
```

## Failure modes and edge cases

1. **`--follow` accepts exactly one pathspec.** Passing two files or a directory (`git log --follow -- src/`) fails or silently disables rename following. Trace one file at a time.
2. **`--follow` does not handle file splits or merges cleanly.** If `utils.py` was split into `strings.py` and `dates.py`, `--follow` can only follow one lineage backward and may miss earlier commits depending on which half scored higher on similarity.
3. **Treeless or blobless partial clones slow down pickaxe.** In `--filter=blob:none` clones, `-S` and `-G` must fetch missing blobs on demand over the network for every commit in the range. Always bound the search with a pathspec (`-- src/`), a date (`--since="6 months ago"`), or a revision range (`v2.0..HEAD`) before running pickaxe in large monorepos.
4. **Binary files are skipped by default.** Git treats binary blobs as un-diffable unless `-a` (`--text`) or a custom `textconv` diff driver is configured in `.gitattributes`.
5. **Pathspecs with `--follow` must not use `--first-parent` blindly.** If a file was renamed inside a topic branch and merged into `main`, `git log --follow --first-parent` sees the merge commit as a single jump; verify with `--stat` if a rename boundary looks suspicious.
