---
title: 'Blame through reformats: .git-blame-ignore-revs'
---

# Blame through reformats: `.git-blame-ignore-revs`

Automated formatters (`black`, `ruff format`, `prettier`, `gofmt`, `clang-format`) keep codebases consistent, but a repository-wide formatting commit rewrites thousands of lines at once. Standard `git blame` then attributes every reformatted line to the formatting commit, burying the engineers who actually wrote the logic. Since Git 2.23, `.git-blame-ignore-revs` lets `git blame` skip those noise commits and attribute lines to their true prior authors.

![Comparison of git blame attribution on pricing.py with and without .git-blame-ignore-revs, including edge cases](../../../images/diagram-vcs-blame-ignore-revs.svg)

## File format and placement

Create a file named `.git-blame-ignore-revs` at the root of your repository. Each non-comment line must contain a **full** commit hash (40 hex characters for SHA-1, 64 for SHA-256). Comments start with `#` and blank lines are ignored:

```text
# Run black 25.1.0 across src/
8f4e2a1c9b7d6e5f4a3b2c1d0e9f8a7b6c5d4e3f

# Convert indentation from tabs to 4 spaces
1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b
```

> [!IMPORTANT]
> **Full hashes only.** Abbreviated SHAs (like `8f4e2a1`) are rejected by `git blame --ignore-revs-file` with `fatal: invalid object name`. Always record the complete hash from `git rev-parse <sha>`.

## Configuring `git blame` locally and in the UI

You can pass the file per invocation or configure Git to apply it automatically in the current repository:

```bash
# One-off invocation
git blame --ignore-revs-file .git-blame-ignore-revs src/pricing.py

# Ignore a single commit ad-hoc without a file
git blame --ignore-rev 8f4e2a1c9b7d6e5f4a3b2c1d0e9f8a7b6c5d4e3f src/pricing.py

# Persist for this repository (recommended)
git config --local blame.ignoreRevsFile .git-blame-ignore-revs
```

GitHub, GitLab, and Gitea natively detect `.git-blame-ignore-revs` on the default branch and apply it automatically in their web blame views.

### Marking lines whose origin is uncertain

When Git skips an ignored commit, it attempts to match each line in the ignored commit back to a line in that commit's parent. If a formatter split one line into three, or rewrote quotes and trailing commas so aggressively that Git cannot confidently map a line back, Git falls back to attributing that line to the commit *before* the ignored commit—or leaves it marked if configured:

```bash
# Prefix lines that were modified by an ignored commit with '?'
git config --local blame.markIgnoredLines true

# Prefix lines that could not be mapped past an ignored commit with '*'
git config --local blame.markUnblamableLines true
```

Enabling `blame.markIgnoredLines` is especially useful during audits: a `?` tells you "the line you see was touched by an ignored reformat, and Git is showing you the best-guess prior commit."

## Runnable example: setting up `.git-blame-ignore-revs`

Run this script to observe `git blame` before and after adding a formatting commit to `.git-blame-ignore-revs`:

```bash
#!/usr/bin/env bash
set -euo pipefail

repo=$(mktemp -d)
cd "$repo"
git init -q

cat <<'EOF' > pricing.py
def total(items): return sum(i["price"] for i in items)
EOF
git add pricing.py
GIT_AUTHOR_NAME="Alice" GIT_AUTHOR_EMAIL="alice@example.com" \
  git commit -q -m "Add total()"

# Bob runs a formatter that wraps the one-liner onto multiple lines
cat <<'EOF' > pricing.py
def total(items):
    return sum(
        i["price"] for i in items
    )
EOF
git add pricing.py
GIT_AUTHOR_NAME="Bob" GIT_AUTHOR_EMAIL="bob@example.com" \
  git commit -q -m "style: format pricing.py"
REFORMAT_SHA=$(git rev-parse HEAD)

echo "=== Without ignore file ==="
git blame pricing.py

cat <<EOF > .git-blame-ignore-revs
# Format pricing.py
$REFORMAT_SHA
EOF
git add .git-blame-ignore-revs
git commit -q -m "chore: add .git-blame-ignore-revs"

echo "=== With --ignore-revs-file ==="
git blame --ignore-revs-file .git-blame-ignore-revs pricing.py

rm -rf "$repo"
```

With `--ignore-revs-file`, `git blame` skips Bob's formatting commit and attributes the `return sum(...)` lines back to Alice.

## Failure modes and operational traps

1. **Setting `blame.ignoreRevsFile` globally breaks other repositories.** If you run `git config --global blame.ignoreRevsFile .git-blame-ignore-revs`, Git will abort with `fatal: could not open object name ...` or `cannot stat '.git-blame-ignore-revs'` in *every* repository that does not have that file. Always set `blame.ignoreRevsFile` with `--local` (or per-directory `includeIf` rules), never globally.
2. **Mixing logic fixes and formatting in the same commit.** If a commit fixes a bug *and* reformats 200 files, adding that commit to `.git-blame-ignore-revs` hides the bugfix from `git blame` forever; omitting it leaves 200 files blaming the wrong author. Keep formatting commits strictly mechanical (`style:` only) with zero behavioral changes.
3. **Rebasing or squash-merging invalidates the SHA.** You can only know the final commit SHA *after* the formatting commit lands on `main`. Commit the formatting change first, grab its merged SHA on `main`, and then open a tiny follow-up commit appending that SHA to `.git-blame-ignore-revs`.
4. **Aggressive multi-line rewrites can misattribute.** If a formatter splits a single 120-character line into 5 lines, Git's line-mapping heuristic may attribute 1 of the 5 lines to Alice and the other 4 to an adjacent line's author or mark them unblamable. Turn on `blame.markIgnoredLines` when investigating subtle bugs around reformatted code.
