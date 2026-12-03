---
title: 'Hands-On: Clean Up a Messy History'
---

# Hands-On: Clean Up a Messy History

Real feature development rarely produces clean commits on the first pass: you commit `wip` checkpoints, fix typos, leave debug print statements, and realize `main` moved forward while you were working. This lab walks through cleaning a 6-commit messy branch into two atomic, tested commits on top of `main`, then verifying with `git range-diff` that no unintended code changes occurred.

## Step 1: Create the Messy Repository

Run the following script to create a repository with a moving `main` branch and a messy `feat/parser` branch:

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -b main
git config user.name "Engineer"
git config user.email "engineer@example.com"

cat <<'EOF' > parser.py
def parse_port(raw: str) -> int:
    return int(raw.strip())
EOF
git add parser.py && git commit -m "chore: initial parser"

# Feature branch accumulates messy commits
git switch -c feat/parser

cat <<'EOF' > parser.py
def parse_port(raw: str) -> int:
    val = int(raw.strip())
    return val
EOF
git add parser.py && git commit -m "wip parser"

echo "print('DEBUG:', raw)" >> parser.py
git add parser.py && git commit -m "debug log"

cat <<'EOF' > parser.py
def parse_port(raw: str) -> int:
    val = int(raw.strip())
    if not (1 <= val <= 65535):
        raise ValueError("port out of range")
    return val
EOF
git add parser.py && git commit -m "feat: validate port range"

cat <<'EOF' > test_parser.py
import unittest
from parser import parse_port

class TestParser(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(parse_port(" 8080 "), 8080)
    def test_invalid(self):
        with self.assertRaises(ValueError):
            parse_port("70000")

if __name__ == "__main__":
    unittest.main()
EOF
git add test_parser.py && git commit -m "oops forgot tests"

sed -i 's/port out of range/invalid TCP port/' parser.py
git add parser.py && git commit -m "fix error message typo"

# Meanwhile, main advances with an unrelated file
git switch main
echo "v1.1" > VERSION
git add VERSION && git commit -m "chore: bump version"

git switch feat/parser
echo "=== Repository created at: $workdir ==="
git log --oneline --graph --all
```

## Step 2: Create a Safety Backup Branch

Before rewriting history, create a lightweight branch pointer at the current tip. If anything goes wrong, you can reset back to it or diff against it later:

```bash
git branch backup/feat-parser
```

## Step 3: Clean and Rebase with Interactive Rebase

Inspect the commits to plan the cleanup:

1. `wip parser` -> keep as the base refactor or fold into `feat: validate port range`.
2. `debug log` -> `drop` (it left a top-level `print('DEBUG:', raw)` that breaks imports).
3. `feat: validate port range` -> `fixup` into the first commit and `reword` to a clear Conventional Commit, or `squash`.
4. `oops forgot tests` -> `reword` to `test: add unit tests for parse_port`.
5. `fix error message typo` -> move up and `fixup` into the validation commit!

Run `git rebase -i main` and arrange the todo list like this:

```text
reword <sha-1> wip parser
drop <sha-2> debug log
fixup <sha-3> feat: validate port range
fixup <sha-5> fix error message typo
reword <sha-4> oops forgot tests
```

Alternatively, execute the exact cleanup non-interactively and run `python3 -m unittest` after *every* rewritten commit with `--exec`:

```bash
GIT_SEQUENCE_EDITOR='python3 -c "
import sys
p = sys.argv[1]
lines = [l for l in open(p) if l.startswith(\"pick \")]
# Order: wip(0), validate(2), typo(4), tests(3), drop debug(1)
out = [
    lines[0].replace(\"pick \", \"reword \", 1),
    lines[2].replace(\"pick \", \"fixup \", 1),
    lines[4].replace(\"pick \", \"fixup \", 1),
    \"exec python3 -m py_compile parser.py\n\",
    lines[3].replace(\"pick \", \"reword \", 1),
    \"exec python3 -m unittest test_parser.py\n\",
    lines[1].replace(\"pick \", \"drop \", 1),
]
open(p, \"w\").writelines(out)
"' GIT_EDITOR='python3 -c "
import sys
p = sys.argv[1]
txt = open(p).read()
if \"wip parser\" in txt:
    open(p, \"w\").write(\"feat: validate TCP port range in parse_port\n\")
elif \"oops forgot tests\" in txt:
    open(p, \"w\").write(\"test: add unit tests for parse_port\n\")
"' git rebase -i main
```

> [!TIP]
> Notice the two `exec` lines: `py_compile` verifies the first commit is syntactically valid on its own, and `unittest` verifies the final commit passes all tests.

## Step 4: Verify Equivalence with `git range-diff`

After the rebase finishes, compare the old messy range (`main..backup/feat-parser`) against the new clean range (`main..HEAD`):

```bash
git range-diff main backup/feat-parser HEAD
```

And check the raw file diff between the backup and `HEAD` to confirm only the `debug log` line was removed:

```bash
git diff backup/feat-parser HEAD
```

Once verified, delete the temporary backup branch:

```bash
git branch -D backup/feat-parser
```

## Failure Modes to Watch

- **Dropping a commit without checking `git diff` afterward**: Always run `git diff backup/feat-parser HEAD` after dropping or editing commits to verify no unintended lines disappeared.
- **Putting `fixup` on the first line**: The first commit in a rebase todo list has no preceding commit to fold into; Git will abort with `Cannot 'fixup' without a previous commit`.
- **Force-pushing without lease protection**: If `feat/parser` was already pushed for review, push the cleaned history with `git push --force-with-lease --force-if-includes`.

For more on comparing rewritten commit ranges, see [git range-diff](../01-commits-and-history/12-git-range-diff.md) and [Interactive Rebase](02-interactive-rebase.md).
