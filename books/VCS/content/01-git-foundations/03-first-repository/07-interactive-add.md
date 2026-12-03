---
title: 'Interactive add: stage hunks with git add -p'
---

# Interactive add: stage hunks with git add -p

During active development, a single working tree often accumulates unrelated edits: a bug fix, a refactor, and temporary debug logging in the same file. Committing everything with `git add .` bundles unrelated changes into one commit, complicating code review and breaking `git bisect` or `git revert`. `git add -p` (`--patch`) lets you inspect and stage individual diff hunks selectively.

## Hunk Anatomy and the Three Trees

`git add -p` compares the **index** (staging area) against the **working tree** and presents each contiguous block of changes—called a **hunk**—for approval.

```text
+-------------------------------------------------------+
| @@ -12,6 +12,8 @@ def process_order(order):           |
|  def validate(order):                                 |
| -    if order.total < 0:                              |
| +    if order.total <= 0:                             |
|          raise ValueError("invalid total")            |
| +    logger.debug("validated order %s", order.id)     |
|      return True                                      |
+-------------------------------------------------------+
```

The header `@@ -12,6 +12,8 @@` means: starting at line 12 of the index version, 6 lines are shown; starting at line 12 of the working-tree version, 8 lines are shown. Lines starting with `-` exist only in the index; lines starting with `+` exist only in the working tree; lines starting with a space are unchanged context lines (3 lines before and after by default).

## Interactive Prompt Commands

Running `git add -p` (or `git add -p <file>`) prompts at each hunk with `Stage this hunk [y,n,q,a,d,s,e,?]?`:

| Key | Action | When to Use |
| :--- | :--- | :--- |
| `y` | Stage this hunk | The entire hunk belongs in the next commit |
| `n` | Do not stage this hunk | Leave this hunk in the working tree for a later commit |
| `q` | Quit | Stop staging; keep hunks already marked `y` |
| `a` | Stage this and all remaining hunks in this file | Remaining hunks in the file belong together |
| `d` | Do not stage this or any remaining hunks in this file | Skip the rest of the current file |
| `s` | Split the hunk into smaller hunks | Two unrelated edits are separated by at least one context line |
| `e` | Manually edit the hunk in `$EDITOR` | Unrelated edits are on adjacent lines with no context between them |
| `j` / `k` | Jump to next / previous undecided hunk | Navigate large diffs (`J`/`K` include already-decided hunks) |
| `/` | Search for a hunk matching a regex | Jump directly to a specific symbol or change |
| `?` | Print help summary | Reference available keys at the prompt |

> [!NOTE]
> `git add -p` only inspects **tracked** files. Newly created untracked files do not appear in `git add -p`. To stage part of a new file interactively, register its path in the index first with `git add -N <file>` (`--intent-to-add`), then run `git add -p <file>`.

## Splitting and Editing Hunks

### Automatic Splitting with `s`

If a hunk contains two separate changes with at least one unchanged context line between them, press `s`. Git divides the hunk at the unchanged boundary and prompts for each sub-hunk individually.

### Manual Hunk Editing with `e`

When a bug fix and a debug statement sit on adjacent lines, `s` is unavailable because there is no unchanged line to split on. Pressing `e` opens the hunk in your configured editor (`core.editor`).

Suppose the working tree has both a boundary fix and a `print` debug line:

```diff
# Manual hunk editor
@@ -10,4 +10,5 @@
 def parse_port(raw):
-    port = int(raw)
+    port = int(raw.strip())
+    print("DEBUG:", port)
     return port
```

To stage **only** `port = int(raw.strip())` and leave `print("DEBUG:", port)` unstaged in the working tree:

1. **Delete** the `+    print("DEBUG:", port)` line from the editor buffer. (Removing a `+` line tells Git not to stage that addition; it remains untouched in your working tree.)
2. Save and close the editor.

To keep an old line instead of deleting it (i.e., skip a `-` removal), replace the leading `-` with a single space (` `). Never delete a `-` line outright—deleting a `-` line removes it from the context and corrupts the patch.

> [!WARNING]
> If you alter context lines or create a mismatch between the hunk content and the patch structure, Git aborts with `error: patch failed` or `Your edited hunk does not apply. Edit again (saying "no" discards!)`. Leave leading spaces on unchanged lines intact and let Git recalculate hunk line counts automatically.

## Runnable Example: Separating a Fix from Debug Code

```bash
mkdir -p /tmp/patch-lab && cd /tmp/patch-lab
git init -q
cat <<'EOF' > calc.py
def divide(a, b):
    return a / b

def multiply(a, b):
    return a * b
EOF
git add calc.py && git commit -q -m "feat: initial calc"

cat <<'EOF' > calc.py
def divide(a, b):
    if b == 0:
        raise ValueError("division by zero")
    return a / b

def multiply(a, b):
    print("DEBUG multiply", a, b)
    return a * b
EOF
```

Running `git add -p calc.py` presents two hunks (or one hunk if within 3 context lines—press `s` to split). Stage the `divide` zero-check with `y`, skip the `multiply` debug print with `n`, then verify what is staged versus unstaged:

```bash
git diff --staged    # Shows ONLY the divide() fix
git diff             # Shows ONLY the remaining debug print
```

## Partial Discarding and Unstaging

The same hunk-selection engine powers other Git commands:

- `git restore -p <file>`: Selectively discard unwanted hunks (such as leftover `print` statements) from the working tree.
- `git restore --staged -p <file>`: Selectively unstage hunks from the index back to the working tree.
- `git stash push -p`: Stash only specific hunks while keeping other edits in the working tree.

## Verification Failure Mode

A common mistake after `git add -p` is running the test suite against the **working tree**, which still contains unstaged edits, and committing a broken staged snapshot.

> [!IMPORTANT]
> Always inspect `git diff --staged` before committing partial changes. To test the exact snapshot that will be committed, stash unstaged work temporarily with `git stash push --keep-index`, run your test suite, commit, and then run `git stash pop`.
