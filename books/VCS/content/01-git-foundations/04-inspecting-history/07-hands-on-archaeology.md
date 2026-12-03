---
title: 'Hands-On: History Archaeology'
---

# Hands-On: History Archaeology

Real-world debugging rarely stops at a single `git blame` call. A buggy line may have been reformatted last week, moved from another module last quarter, and modified in place a year ago. This hands-on lab constructs a realistic multi-commit repository and walks through a complete forensic investigation using `git blame`, `git log --follow`, `git log -L`, `git log -S` / `-G`, and `git show`.

## Building the lab repository

Run the setup script below to create a self-contained repository in `/tmp/git-archaeology-lab` with four commits that simulate common history obstructions: an initial implementation, a subtle regression, a file move with a rename, and a formatting pass.

```bash
#!/usr/bin/env bash
set -euo pipefail

rm -rf /tmp/git-archaeology-lab
mkdir -p /tmp/git-archaeology-lab
cd /tmp/git-archaeology-lab
git init -q

echo "*.py diff=python" > .gitattributes
git add .gitattributes
git commit -q -m "Configure python diff driver"

# Commit 1: original implementation by Alice
mkdir -p app
cat <<'EOF' > app/legacy_billing.py
def apply_discount(price_cents, pct):
    if pct < 0 or pct > 100:
        raise ValueError("invalid discount")
    return int(price_cents * (100 - pct) / 100)
EOF
git add app/legacy_billing.py
GIT_AUTHOR_NAME="Alice Chen" GIT_AUTHOR_EMAIL="alice@example.com" \
  git commit -q -m "Add initial apply_discount helper"

# Commit 2: Bob introduces a silent rounding bug (uses // instead of round)
# Wait: he also adds a second function to shift line numbers later
cat <<'EOF' > app/legacy_billing.py
def format_cents(cents):
    return f"${cents / 100:.2f}"

def apply_discount(price_cents, pct):
    if pct < 0 or pct > 100:
        raise ValueError("invalid discount")
    return price_cents * (100 - pct) // 100
EOF
git add app/legacy_billing.py
GIT_AUTHOR_NAME="Bob Patel" GIT_AUTHOR_EMAIL="bob@example.com" \
  git commit -q -m "Add format_cents and switch discount to integer division"
git tag v1.0.0

# Commit 3: Carol extracts and renames the file to app/pricing.py
git mv app/legacy_billing.py app/pricing.py
GIT_AUTHOR_NAME="Carol Diaz" GIT_AUTHOR_EMAIL="carol@example.com" \
  git commit -q -m "Move legacy_billing.py to pricing.py"

# Commit 4: Dave runs a formatter that wraps lines and adjusts whitespace
cat <<'EOF' > app/pricing.py
def format_cents(cents):
    return f"${cents / 100:.2f}"


def apply_discount(price_cents, pct):
    if pct < 0 or pct > 100:
        raise ValueError(
            "invalid discount"
        )
    return (
        price_cents * (100 - pct) // 100
    )
EOF
git add app/pricing.py
GIT_AUTHOR_NAME="Dave Kim" GIT_AUTHOR_EMAIL="dave@example.com" \
  git commit -q -m "style: format app/pricing.py with black"
git tag v1.1.0
```

## Step 1: Discover why `git blame` points to the wrong person

Suppose a bug report arrives: `apply_discount(199, 10)` returns `179` instead of `180` because integer floor division (`//`) truncates fractional cents instead of rounding. Start with `git blame`:

```bash
cd /tmp/git-archaeology-lab
git blame -L :apply_discount:app/pricing.py
```

```text
9e4d12a1 (Dave Kim   2026-12-03 ... 5) def apply_discount(price_cents, pct):
...
9e4d12a1 (Dave Kim   2026-12-03 ... 11)         price_cents * (100 - pct) // 100
```

Dave Kim only ran the formatter (`style: format app/pricing.py with black`). Even `git blame -w` still blames Dave on line 11 because the formatter split one line into three lines, which is not a pure whitespace edit.

## Step 2: Bypass the formatting commit

Verify the formatting commit's SHA and re-run `git blame` while ignoring it:

```bash
FORMAT_SHA=$(git log -n 1 --format=%H --grep="style: format")
git blame --ignore-rev "$FORMAT_SHA" -L :apply_discount:app/pricing.py
```

`git blame` now skips Dave's commit and attributes the `// 100` expression back to Bob Patel's commit (`Add format_cents and switch discount to integer division`), even across the file rename!

> [!TIP]
> In production repositories, commit formatting SHAs to `.git-blame-ignore-revs` at the repo root so every developer and forge UI skips them automatically. See [Blame through reformats](08-blame-through-reformats.md).

## Step 3: Trace the function's full evolution with `git log -L`

To inspect every change to `apply_discount` across the rename and formatting pass, run `git log -L`:

```bash
git log -L :apply_discount:app/pricing.py
```

Notice that `git log -L` automatically crosses the `app/legacy_billing.py` → `app/pricing.py` rename boundary and shows all three commits that touched the function's body.

## Step 4: Find when `//` replaced `int(...)` with pickaxe

If you did not know which file held the division logic—or if the line had been deleted entirely—search the commit history for the `// 100` token with `-S` or `-G`:

```bash
# Literal occurrence count change
git log -S "// 100" -p

# Regex match across diff hunks (useful if the expression was edited in place)
git log -G "price_cents.*100" -p
```

`git log -S "// 100" -p` immediately surfaces Bob's commit (`Add format_cents and switch discount to integer division`) because `// 100` went from 0 occurrences to 1 occurrence.

## Step 5: Confirm when the bug shipped

Once you have the offending commit SHA, check which release tags contain it:

```bash
BUG_SHA=$(git log -n 1 --format=%H -S "// 100")
git tag --contains "$BUG_SHA"
```

```text
v1.0.0
v1.1.0
```

The bug shipped in `v1.0.0` and is still present in `v1.1.0`.

## Step 6: Clean up the lab

```bash
cd ~
rm -rf /tmp/git-archaeology-lab
```

## Verification checklist for real investigations

When attributing a production regression, avoid stopping at the first commit that surfaces:

1. **Check the commit message and full patch (`git show <sha>`).** Confirm whether the commit is a formatting pass, a merge commit, or a cherry-pick.
2. **Use `-M -C -C` if lines look newly added in a refactor.** A plain `git blame` stops at file extractions unless copy/move detection is enabled.
3. **Prefer `-G` over `-S` when hunting value changes.** If `timeout = 30` changed to `timeout = 60`, `-S "timeout"` will skip the commit.
4. **Verify containment with `git tag --contains` or `git branch --contains`.** Knowing *who* wrote a line matters far less during an incident than knowing *which releases* are affected.
