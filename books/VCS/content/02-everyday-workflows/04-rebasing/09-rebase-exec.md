---
title: 'rebase --exec: run a command after every replayed commit'
---

# rebase --exec: run a command after every replayed commit

A green CI check on the tip of a pull request proves only that the final snapshot passes. Intermediate commits can still fail to compile, break unit tests, or violate formatting rules—which breaks `git bisect` and makes code review harder. `git rebase --exec` (short form `-x`) automates verification across every commit in a branch by running a shell command after each replayed commit.

## How `rebase --exec` Works

When you pass `--exec "<command>"` to `git rebase`, Git builds the rebase instruction list (`git-rebase-todo`) with an `exec` directive immediately after each `pick` line:

```text
pick a1b2c3d feat: add token parser
exec cargo test
pick e4f5g6h feat: wire parser into CLI
exec cargo test
```

For each `exec` line, Git executes `/bin/sh -c "<command>"` from the repository root (`$GIT_WORK_TREE`) after the preceding commit has been applied to `HEAD`.

- If the command exits with status `0`, Git proceeds to the next instruction.
- If the command exits with a non-zero status, Git pauses the rebase immediately at that commit, leaving the working tree and `HEAD` at the failing commit so you can fix it.

> [!NOTE]
> `git rebase --exec` works with both non-interactive and interactive (`-i`) rebases. When combined with `-i`, the `exec` lines appear directly in your editor so you can reorder, delete, or group them around `squash` and `fixup` steps.

## Running Multiple Commands and Chaining Checks

You can pass `--exec` multiple times in a single invocation. Git inserts the commands in the order specified after each commit:

```bash
git rebase -x 'ruff check .' -x 'pytest -q' origin/main
```

Alternatively, chain commands with `&&` inside one `--exec` argument so a single `exec` line runs them sequentially and stops on the first failure:

```bash
git rebase -x 'go vet ./... && go test ./...' origin/main
```

### Combining `--exec` with `--autosquash`

When cleaning up a branch that contains `fixup!` commits before pushing, combine `--autosquash` with `--exec` and a non-interactive editor so Git folds the fixups first and then verifies every resulting commit:

```bash
GIT_SEQUENCE_EDITOR=true git rebase -i --autosquash --exec 'npm test' origin/main
```

Setting `GIT_SEQUENCE_EDITOR=true` accepts the automatically arranged `git-rebase-todo` without opening your text editor.

## Handling Failures Mid-Rebase

When an `exec` command fails, Git prints the failing command and exit code and drops you back to your shell:

```text
Executing: ./test.sh
...
Execution failed: ./test.sh
You can fix the problem, and then run

  git rebase --continue
```

At this point, `HEAD` points to the commit that just failed verification. To repair the commit in place:

1. Edit the files to fix the bug or formatting issue.
2. Stage the changes with `git add`.
3. Amend the current commit: `git commit --amend --no-edit`.
4. Resume the rebase: `git rebase --continue`.

Git does not re-run the failed `exec` line automatically on `--continue` unless you add it back or re-verify before continuing, so always run the failing command manually before `git rebase --continue` to confirm the fix passes.

> [!WARNING]
> If your `exec` command modifies tracked files (such as running `gofmt -w .` or `prettier --write .`) without committing the changes, the working tree becomes dirty. The next `pick` in the rebase will fail unless you amend the commit or configure auto-formatting intentionally.

### Auto-Formatting Every Commit Intentionally

You can use `--exec` to apply a formatter across every commit in a branch by amending automatically when changes occur:

```bash
git rebase -x 'gofmt -w . && git commit -a --amend --no-edit' origin/main
```

Because `git commit -a --amend --no-edit` exits `0` even when there are no changes? No—`git commit` exits `1` when there is nothing to amend unless `--allow-empty` is passed or you guard with `git diff --quiet`:

```bash
git rebase -x 'gofmt -w . && (git diff --quiet || git commit -a --amend --no-edit)' origin/main
```

Guarding with `git diff --quiet` ensures the command only amends when `gofmt` actually modified tracked files, and exits `0` otherwise.

## Runnable Example: Catching a Broken Intermediate Commit

The following script creates a repository with three feature commits on top of `main`. Commit 2 introduces a failing check that commit 3 later hides. Running `git rebase -x` catches commit 2 immediately.

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -b main
git config user.name "Dev"
git config user.email "dev@example.com"

cat <<'EOF' > check.sh
#!/usr/bin/env bash
grep -q "healthy=true" config.txt
EOF
chmod +x check.sh
echo "healthy=true" > config.txt
git add check.sh config.txt
git commit -m "chore: initial config and health check"

git switch -c feat/update
echo "step=1" >> config.txt
git commit -am "feat: step 1"

# Commit 2 breaks the invariant
sed -i 's/healthy=true/healthy=false/' config.txt
git commit -am "feat: step 2 (breaks check)"

# Commit 3 restores it, masking the intermediate failure
sed -i 's/healthy=false/healthy=true/' config.txt
echo "step=3" >> config.txt
git commit -am "feat: step 3 (restores check)"

echo "=== Tip passes ==="
./check.sh && echo "PASS at tip"

echo "=== Replaying commits with --exec ==="
if ! git rebase -x './check.sh' main; then
  echo "Rebase paused at failing commit:"
  git log -1 --oneline
  # Fix commit 2 in place
  sed -i 's/healthy=false/healthy=true/' config.txt
  git commit -am "feat: step 2 (fixed)"
  ./check.sh
  git rebase --continue
fi

echo "=== Final clean history ==="
git log --oneline
```

Running this script pauses at `feat: step 2 (breaks check)`, repairs that commit, and finishes with all three commits passing `./check.sh`.

## Failure Modes and Pitfalls

### Untracked Build Artifacts Polluting Subsequent Picks

Compilers and test runners often generate untracked files (`build/`, `target/`, `.pytest_cache/`, `node_modules/`). If those paths are not in `.gitignore`, an upcoming commit that creates or moves files at the same path will fail with an untracked-file collision. Ensure build outputs are ignored in `.gitignore` or use an out-of-tree build directory.

### Shell Quoting Traps

Because Git passes the `--exec` string to `/bin/sh -c`, nested quotes and shell expansions (`$VAR`) are evaluated when `exec` runs, not when you invoke `git rebase`—unless your outer interactive shell expands them first. Always wrap the `--exec` argument in single quotes when it contains variables or subshells:

```bash
# Single quotes defer evaluation until each commit runs
git rebase -x 'echo "Testing $(git rev-parse --short HEAD)" && pytest' main
```

### Slow Test Suites Across Long Branches

Running a 10-minute integration suite across 20 commits takes over three hours. Keep `--exec` fast by targeting unit tests, type checks, or a compile step, and reserve full end-to-end suites for the tip commit or CI.

> [!TIP]
> If you only need to find *which* existing commit broke a check without rewriting hashes, use `git bisect run` instead of `git rebase --exec`. Use `rebase --exec` when you intend to fix intermediate commits before sharing them.

## Related Chapters

- [Interactive Rebase](02-interactive-rebase.md)
- [Autosquash and Fixup](08-autosquash-and-fixup.md)
- [Interactive Rebase from the Merge-Base](11-rebase-interactive-from-merge-base.md)
