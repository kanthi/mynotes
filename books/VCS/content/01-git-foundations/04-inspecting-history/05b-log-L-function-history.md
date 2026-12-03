---
title: 'git log -L: The History of One Function'
---

# git log -L: The History of One Function

Whole-file logs (`git log -p -- file.py`) bury changes to a single function inside unrelated edits elsewhere in the file. `git log -L` narrows history to a specific line range or named function, dynamically adjusting the line bounds backward through every commit so you see only the patches that touched that block.

![Line-range and function-level history tracking with git log -L showing how line bounds shift backward across commits](../../../images/diagram-vcs-log-L-function-history.svg)

## Two ways to invoke `git log -L`

`git log -L` accepts either explicit line numbers or a function/symbol name regex:

```bash
# Track lines 45 through 70 of src/pricing.py
git log -L 45,70:src/pricing.py

# Track a line range starting at line 45 for 25 lines (+25) or 25 lines before (-25)
git log -L 45,+25:src/pricing.py

# Track a named function or method
git log -L :calculate_total:src/pricing.py
```

When using `-L`, do **not** pass a separate `-- <path>` pathspec at the end of the command; the file path is already embedded after the colon (`:src/pricing.py`).

### How Git resolves `:funcname:`

To locate `:calculate_total:` without a full AST parser, Git uses its built-in **xfuncname** hunk-header regexes—the same patterns that populate the `@@ ... @@ def calculate_total(...)` context in `git diff`.

Git ships built-in drivers for common languages (`python`, `go`, `rust`, `java`, `cpp`, `ruby`, `php`, `bash`, `markdown`, and more), but it only activates a language-specific driver when `.gitattributes` maps the file extension to that driver:

```gitattributes
*.py   diff=python
*.go   diff=golang
*.rs   diff=rust
*.ts   diff=typescript
```

Without a matching `diff=<lang>` attribute (or a custom `diff.<driver>.xfuncname` in `.gitconfig`), Git falls back to a generic C-like heuristic that looks for unindented lines starting with an alphabetic character, `_`, or `$`. That generic fallback works for top-level C functions and Go `func` declarations, but often fails on indented class methods, decorators, or TypeScript arrow functions.

> [!TIP]
> If `:funcname:` matches the wrong block or reports `no match`, configure `*.py diff=python` (or the appropriate language) in `.gitattributes` or `.git/info/attributes`.

## Watching line boundaries shift across commits

As `git log -L` walks backward from `HEAD`, it tracks the exact start and end line numbers of the target block through every preceding commit:

1. If an unrelated commit inserts 10 lines *above* the function, Git shifts the tracked range up by 10 lines in the parent commit and **omits** that unrelated commit from the output.
2. If a commit modifies, adds, or deletes any line *inside* the tracked range, Git prints the commit and the scoped diff for that range.
3. If the file was renamed in an earlier commit, `git log -L` follows the rename automatically without requiring `--follow`.

You can combine `-L` with standard `git log` filters to focus on recent changes or inspect multiple functions at once:

```bash
# Last 5 commits touching calculate_total
git log -n 5 -L :calculate_total:src/pricing.py

# Commits in the last 90 days touching either of two functions
git log --since="90 days ago" \
  -L :calculate_total:src/pricing.py \
  -L :apply_discount:src/pricing.py

# Suppress patches and show only commit headers
git log -s -L :calculate_total:src/pricing.py
```

## Runnable example: tracking a function across shifts and edits

This script creates a Python repository, enables the `python` diff driver, inserts unrelated code above a target function, and demonstrates how `git log -L` filters out the noise:

```bash
#!/usr/bin/env bash
set -euo pipefail

repo=$(mktemp -d)
cd "$repo"
git init -q

echo "*.py diff=python" > .gitattributes
cat <<'EOF' > billing.py
def helper_a():
    return 1

def calculate_tax(amount, rate):
    return round(amount * rate, 2)
EOF
git add .gitattributes billing.py
git commit -q -m "Add helper_a and calculate_tax"

# Unrelated change above calculate_tax (shifts line numbers down)
cat <<'EOF' > billing.py
def helper_a():
    return 1

def helper_b():
    return 2

def calculate_tax(amount, rate):
    return round(amount * rate, 2)
EOF
git add billing.py
git commit -q -m "Add helper_b (unrelated)"

# Actual logic fix inside calculate_tax
cat <<'EOF' > billing.py
def helper_a():
    return 1

def helper_b():
    return 2

def calculate_tax(amount, rate):
    if amount < 0:
        raise ValueError("negative amount")
    return round(amount * rate, 2)
EOF
git add billing.py
git commit -q -m "Guard negative amounts in calculate_tax"

echo "=== Function history (helper_b commit is excluded) ==="
git log --oneline -s -L :calculate_tax:billing.py

rm -rf "$repo"
```

Notice that `Add helper_b (unrelated)` does not appear in the output, even though it shifted `calculate_tax` from line 4 to line 7.

## Failure modes and edge cases

1. **Function renames stop at the rename or mis-track.** `git log -L :new_name:file.py` resolves `:new_name:` at the starting commit (`HEAD`) into a concrete line range `[start, end]` and then tracks *those line bounds* backward—even if the function was originally named `old_name`. However, if the function was extracted from a larger function or split across files, the line-range heuristic can drift.
2. **Regex matches the first occurrence in the file.** `:funcname:` is a regular expression, not an exact symbol lookup. `:init:` will match `def __init_subclass__` if that appears earlier in the file. Anchor the pattern when needed (e.g., `-L ':def init(:app.py'`).
3. **Missing `diff=<lang>` driver breaks indented methods.** Without `*.py diff=python` or `*.ts diff=typescript` in `.gitattributes`, indented methods inside classes may not be recognized as function headers, causing `-L` to extend the range all the way to the next top-level declaration or end of file.
4. **Performance on deep histories.** `git log -L` computes line-level diffs at every commit touching the file. On files with thousands of commits, bound the walk with `-n 20` or `--since="1 year ago"`.
