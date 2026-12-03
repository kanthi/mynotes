---
title: 'Hands-On: git bisect'
---

# Hands-On: git bisect

This lab builds a self-contained Git repository with 32 commits, injects a subtle regression and an unbuildable commit into the middle of the history, and walks through both manual and automated `git bisect` sessions.

## Setup: Generate the Lab Repository

Run the following script to create `/tmp/bisect-lab` with a Python CLI (`calc.py`), a test script, a known-good tag `v1.0`, an unbuildable commit (syntax error), and a silent logic regression:

```bash
rm -rf /tmp/bisect-lab
mkdir -p /tmp/bisect-lab && cd /tmp/bisect-lab
git init -b main

cat <<'EOF' > calc.py
import sys

def total_price(cents: int, qty: int) -> int:
    return cents * qty

if __name__ == "__main__":
    print(total_price(int(sys.argv[1]), int(sys.argv[2])))
EOF

git add calc.py
git commit -m "init: add total_price calculator"
git tag v1.0

for i in $(seq 1 30); do
  if [[ "$i" -eq 12 ]]; then
    # Inject an unbuildable commit (syntax error)
    printf 'def broken(:\n' >> calc.py
    git commit -am "wip: broken syntax at step $i"
    # Fix syntax in the next commit without fixing/introducing the logic bug
    sed -i '/def broken(:/d' calc.py
    git commit -am "fix: remove broken syntax after step $i"
    continue
  fi

  if [[ "$i" -eq 18 ]]; then
    # Inject the silent logic regression: off-by-one in qty
    sed -i 's/return cents \* qty/return cents * (qty - 1)/' calc.py
    git commit -am "refactor(pricing): adjust quantity calculation"
    continue
  fi

  printf '# routine maintenance %s\n' "$i" >> NOTES.md
  git add NOTES.md
  git commit -m "chore: maintenance commit $i"
done
```

Verify the bug exists on `HEAD` and is absent on `v1.0`:

```bash
python3 calc.py 500 3   # Prints 1000 (bug: expected 1500)
git show v1.0:calc.py | python3 - 500 3
```

## Part 1: Manual Bisect with `skip`

Start a manual bisect session between `HEAD` (bad) and `v1.0` (good):

```bash
git bisect start HEAD v1.0
```

At each midpoint, check syntax first, then run the calculation:

```bash
python3 -m py_compile calc.py && python3 calc.py 500 3
```

- If `py_compile` fails (the commit from step 12), run `git bisect skip`.
- If the output is `1500`, run `git bisect good`.
- If the output is `1000`, run `git bisect bad`.

After roughly 5 steps, Git identifies the exact commit (`refactor(pricing): adjust quantity calculation`). Inspect the log and reset:

```bash
git bisect log
git bisect reset
```

Confirm you are back on `main`:

```bash
git branch --show-current
```

## Part 2: Automated Bisect with `git bisect run`

Write the test wrapper **outside** `/tmp/bisect-lab` so `git checkout` never touches it:

```bash
cat <<'EOF' > /tmp/test-calc.sh
#!/usr/bin/env bash
set -uo pipefail

# 125 tells git bisect to skip uncompilable commits
python3 -m py_compile calc.py 2>/dev/null || exit 125

out=$(python3 calc.py 500 3)
if [[ "$out" == "1500" ]]; then
  exit 0
fi
exit 1
EOF

chmod +x /tmp/test-calc.sh
```

Run the automated search from `/tmp/bisect-lab`:

```bash
cd /tmp/bisect-lab
git bisect start HEAD v1.0
git bisect run /tmp/test-calc.sh
```

Git completes all steps automatically, skips commit 12 via exit code `125`, and reports the commit from step 18 as the first bad commit. Clean up:

```bash
git bisect reset
```

## Part 3: Replay and Custom Terms Exercise

Simulate finding the commit that *repaired* the syntax error from step 12 by bisecting between commit 12's SHA and `HEAD` using custom terms:

```bash
bad_syntax_sha=$(git log --grep="broken syntax at step 12" --format=%H -n 1)

git bisect start --term-old=uncompilable --term-new=compiles
git bisect compiles HEAD
git bisect uncompilable "$bad_syntax_sha"

git bisect run bash -c '
  if python3 -m py_compile calc.py 2>/dev/null; then
    exit 1   # compiles -> term-new
  else
    exit 0   # uncompilable -> term-old
  fi
'
```

Git pinpoints `fix: remove broken syntax after step 12` as the first `compiles` commit. Finish by resetting and removing the temporary lab directory:

```bash
git bisect reset
rm -rf /tmp/bisect-lab /tmp/test-calc.sh
```

Related chapters: [Binary Searching Bugs with Git Bisect](01-binary-search-bugs.md), [Automate Bisect with Tests](02-automate-with-tests.md), and [2 AM Production Debugging](03-production-debugging.md).
