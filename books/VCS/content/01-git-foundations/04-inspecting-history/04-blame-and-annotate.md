---
title: 'git blame: who last touched this line'
---

# git blame: who last touched this line

`git blame` attributes each line of a file to the commit that last modified it, along with the author and timestamp of that commit. Git does not store line-level ownership metadata in its object database; instead, `git blame` walks the commit graph backward from a target revision, diffing parent and child trees and propagating line ownership until every line in the target file is accounted for.

## Reading the default output

Running `git blame <file>` prints one line per line in the file:

```bash
git blame src/pricing.py
```

```text
^a1b2c3d (Alice Chen  2025-02-10 09:14:22 +0000  1) def calculate_total(items, tax_rate):
4f8e9a1b (Bob Patel   2025-05-18 16:42:05 +0000  2)     subtotal = sum(item.price for item in items)
9c0d1e2f (Alice Chen  2026-01-09 11:03:47 +0000  3)     if subtotal < 0:
9c0d1e2f (Alice Chen  2026-01-09 11:03:47 +0000  4)         raise ValueError("subtotal cannot be negative")
4f8e9a1b (Bob Patel   2025-05-18 16:42:05 +0000  5)     return round(subtotal * (1 + tax_rate), 2)
```

Each column carries a specific piece of provenance:

| Field | Example | Meaning |
| :--- | :--- | :--- |
| Commit SHA | `4f8e9a1b` | Abbreviated commit hash. A leading `^` marks a boundary commit (the root commit or the oldest commit in a bounded range). |
| Author & timestamp | `(Bob Patel 2025-05-18 ...)` | Author metadata from the commit object (not necessarily the committer). |
| Line number | `2` | 1-based line number in the target revision. |
| Line content | `subtotal = sum(...)` | Exact text of the line at the target revision. |

> [!NOTE]
> `git annotate` is an older alias for `git blame` with a slightly different column order (`SHA\t(<author>\t<date>\t<line>)<text>`) retained for CVS/SVN compatibility. Use `git blame` for all interactive work and scripting.

## Scoping and filtering attribution

Unfiltered `git blame` stops at the most recent syntactic change to a line. In practice, you need flags that narrow the search window or look past cosmetic edits and code motion.

| Flag | Purpose | Example |
| :--- | :--- | :--- |
| `-L <start>,<end>` | Restrict attribution to a line range or regex/function | `git blame -L 40,65 src/pricing.py` |
| `-L :<funcname>` | Attribute only a named function | `git blame -L :calculate_total src/pricing.py` |
| `-w` | Ignore whitespace-only changes when comparing parent/child | `git blame -w src/pricing.py` |
| `-M` | Detect lines moved or copied within the same file | `git blame -M src/pricing.py` |
| `-C` | Detect lines copied from other files modified in the same commit | `git blame -C src/pricing.py` |
| `-C -C` | Also search files in the commit that created the target file | `git blame -C -C src/pricing.py` |
| `-C -C -C` | Search all commits in history for the origin of copied lines | `git blame -C -C -C src/pricing.py` |
| `--first-parent` | Follow only the first parent of merge commits | `git blame --first-parent main -- src/pricing.py` |
| `-e` | Show author email addresses instead of display names | `git blame -e src/pricing.py` |
| `--porcelain` | Emit stable, machine-readable key-value blocks | `git blame --porcelain src/pricing.py` |

### Tracking code motion with `-M` and `-C`

When a function is extracted from `legacy.py` into `pricing.py`, a plain `git blame pricing.py` attributes every line to the extraction commit. Adding `-C -C` instructs Git to inspect other files in the extraction commit (and in the creation commit) to find where those lines originated.

```bash
# Attribute lines to their original author across file splits and renames
git blame -w -M -C -C src/pricing.py
```

By default, `-M` and `-C` require at least 20 alphanumeric characters on a moved/copied block to avoid false positives on boilerplate lines like `return` or `}`. You can tune that threshold by appending a number, such as `-M40` or `-C30`.

### Pinning blame to a historical revision or range

You can inspect a file as it existed at any commit or tag, or bound how far back Git walks:

```bash
# Blame pricing.py as it existed at tag v2.1.0
git blame v2.1.0 -- src/pricing.py

# Walk back only as far as v2.0.0; older lines appear with a leading ^
git blame v2.0.0..HEAD -- src/pricing.py
```

### Parsing blame in scripts with `--porcelain`

Never parse human-readable `git blame` output in CI tools or editor plugins; author names with parentheses, localized dates, and variable column widths break regexes. Use `--porcelain` or `--line-porcelain`:

```bash
git blame --line-porcelain -L 1,2 src/pricing.py
```

```text
9c0d1e2f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c3d 3 3 1
author Alice Chen
author-mail <alice@example.com>
author-time 1767956627
author-tz +0000
committer Alice Chen
committer-mail <alice@example.com>
committer-time 1767956627
committer-tz +0000
summary Reject negative subtotals
filename src/pricing.py
	if subtotal < 0:
```

`--porcelain` prints full commit headers only the first time a SHA appears, whereas `--line-porcelain` repeats the full metadata block for every line for simpler line-by-line streaming.

## Runnable example: attribution across moves and whitespace

Run this script in a temporary directory to observe how `-w` and `-C -C` recover true authorship after a file extraction and re-indentation:

```bash
#!/usr/bin/env bash
set -euo pipefail

repo=$(mktemp -d)
cd "$repo"
git init -q

cat <<'EOF' > app.py
def validate_order(total):
    if total <= 0:
        raise ValueError("must be positive")
    return True
EOF
git add app.py
GIT_AUTHOR_NAME="Alice" GIT_AUTHOR_EMAIL="alice@example.com" \
  git commit -q -m "Add validate_order"

# Extract validate_order into validators.py and change indentation
cat <<'EOF' > validators.py
class OrderValidator:
  def validate_order(self, total):
      if total <= 0:
          raise ValueError("must be positive")
      return True
EOF
cat <<'EOF' > app.py
from validators import OrderValidator
EOF
git add app.py validators.py
GIT_AUTHOR_NAME="Bob" GIT_AUTHOR_EMAIL="bob@example.com" \
  git commit -q -m "Extract OrderValidator with 2-space indent"

echo "=== Default blame ==="
git blame validators.py

echo "=== Blame with -w -C -C ==="
git blame -w -C -C validators.py

rm -rf "$repo"
```

In the default output, Bob owns all five lines of `validators.py`. With `-w -C -C`, Git attributes the `if total <= 0:`, `raise ValueError(...)`, and `return True` lines back to Alice's original commit in `app.py`.

## Failure modes and edge cases

1. **Squash-merged pull requests hide original authors.** When a feature branch is squash-merged into `main`, Git creates a single new commit with one author. `git blame` cannot see the squashed commits because they are not in `main`'s history; check the pull request or merge trailer instead.
2. **Cherry-picks create new commits.** A cherry-picked fix receives a new SHA and a new committer timestamp (though it preserves the original author by default). `git blame` points to the cherry-picked commit on the current branch, not the upstream commit.
3. **Shallow clones truncate blame.** In CI environments cloned with `git clone --depth=1`, every line in the repository is attributed to the single shallow boundary commit (`^<sha>`). Run `git fetch --unshallow` (or use a treeless partial clone `--filter=tree:0`) before running blame diagnostics.
4. **Line deletion is invisible to `git blame`.** Because `git blame` only attributes lines that *exist* in the target revision, it cannot tell you who deleted a check or removed a line. Use [Pickaxe and `--follow`](05-pickaxe-and-follow.md) (`git log -S` or `-G`) to find deletions.
5. **Bulk reformats obscure logic changes.** A single `prettier`, `black`, or `gofmt` commit rewrites thousands of lines. Use [Blame through reformats](08-blame-through-reformats.md) (`.git-blame-ignore-revs`) rather than relying solely on `-w`, because formatters often wrap lines and change quotes, not just whitespace.
