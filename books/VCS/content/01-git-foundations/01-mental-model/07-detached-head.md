---
title: 'Detached HEAD: explore history without a branch tip'
---

# Detached HEAD: explore history without a branch tip

Normally, `HEAD` is a symbolic reference pointing to a local branch (`ref: refs/heads/main`). In **detached `HEAD`** state, `.git/HEAD` contains a raw commit object ID directly—meaning no branch pointer is attached to your current position.

```text
Attached HEAD:   HEAD ──▶ refs/heads/main ──▶ [ C2 ] ──▶ [ C1 ]
Detached HEAD:   HEAD ──────────────────────▶ [ C1 ]
```

## When Git Enters Detached HEAD

Detached `HEAD` is a normal, non-error state triggered whenever you check out a target that is not a local branch name:

- Checking out a specific commit hash: `git switch --detach a1b2c3d`
- Checking out a tag: `git switch --detach v2.4.0`
- Checking out a remote-tracking branch directly: `git switch --detach origin/main`
- Running `git bisect` to test historical commits
- Pausing mid-conflict during `git rebase` (Git detaches `HEAD` onto the target base while replaying commits)

Verify the exact state of `HEAD` at any time:

```bash
# Returns exit code 1 with "ref HEAD is not a symbolic ref" when detached
git symbolic-ref -q HEAD || echo "Detached at $(git rev-parse --short HEAD)"
```

## Committing While Detached

Git allows you to modify files, stage them, and create commits while `HEAD` is detached. Each new commit updates `.git/HEAD` directly to the new commit ID, while every existing branch remains untouched:

```bash
mkdir -p /tmp/detached-demo && cd /tmp/detached-demo
git init -b main
echo "v1" > app.txt && git add app.txt && git commit -m "c1"
echo "v2" > app.txt && git commit -am "c2"

# Detach onto c1
git switch --detach HEAD~1

# Create an experimental commit while detached
echo "exp" > exp.txt && git add exp.txt && git commit -m "experimental"
git log --oneline --decorate -n 2
```

```text
9d4e21a (HEAD) experimental
7f3a801 c1
```

## Saving or Discarding Detached Work

At this point, commit `9d4e21a` is reachable **only** from `HEAD` (and `HEAD`'s reflog).

- **To keep the commits:** Create a branch at the current `HEAD` before switching away:

  ```bash
  git switch -c feat/saved-experiment
  ```

- **To discard the commits:** Simply switch back to a branch (`git switch main`). Git warns you that you are leaving commits behind and prints their hashes so you can recover them if needed.

## Recovering Orphaned Detached Commits

If you switched back to `main` and later realize you needed a commit created while detached, it is still in `.git/objects/` until garbage collection expires the `HEAD` reflog (default 30 days for unreachable commits).

```bash
# Find the orphaned commit in HEAD's reflog
git reflog --date=relative -n 10

# Create a branch at the lost commit ID
git branch recovered-work <commit-oid>
```

If the reflog was cleared or expired before `git gc` ran, scan the object database for unreachable commits:

```bash
git fsck --unreachable --no-reflogs | grep 'unreachable commit'
```

## Production Context: Detached HEAD in CI/CD

Most CI/CD runners (GitHub Actions `actions/checkout`, GitLab Runner, Buildkite) check out commits in **detached `HEAD`** mode by default—either at the PR merge commit (`refs/pull/<id>/merge`) or the exact tagged SHA.

> [!IMPORTANT]
> **Failure mode — Scripts assuming `HEAD` is a branch:** Release or versioning scripts that run `git symbolic-ref --short HEAD` or `git rev-parse --abbrev-ref HEAD` return `HEAD` (or fail) inside CI runners. Read the branch name from the CI environment variable (such as `GITHUB_REF_NAME` or `CI_COMMIT_BRANCH`) rather than assuming an attached `HEAD`.

> [!WARNING]
> **Failure mode — `git pull` or `git push` while detached:** Running `git pull` without arguments in detached `HEAD` fails because there is no current branch with an upstream tracking config. Similarly, `git push origin` fails unless you specify the refspec explicitly (`git push origin HEAD:refs/heads/target-branch`).
