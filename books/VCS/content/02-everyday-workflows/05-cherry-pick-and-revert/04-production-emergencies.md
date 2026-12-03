---
title: Production Emergency Scenarios
---

# Real Production Emergency Scenarios

During a production outage, Git operations must be fast, reversible, and safe for every engineer and CI runner pulling from the repository. The primary rule of incident response is **restore service first, investigate root cause second, and never rewrite shared history under pressure**.

## Decision Matrix for Production Incidents

| Incident | Immediate Git Action | Why |
| :--- | :--- | :--- |
| Bad PR merged to `main` and deployed | `git revert -m 1 <merge-sha>` | Restores `main` without breaking clones or CI |
| Bad squashed commit at `HEAD` | `git revert --no-edit HEAD` | Appends clean rollback commit |
| Bug in production tag `v2.4.0`, `main` has unreleased code | Fix on `main`, then `git cherry-pick -x` to `release/v2.4` | Ships surgical patch without unreleased features |
| Accidental force-push on shared branch | Recover SHA from reflog / PR ref, `git push --force-with-lease` | Restores lost commits safely |
| Secret/API key pushed to `main` | **Rotate secret immediately**, then scrub history if required | `git revert` leaves the secret in git history |

## Scenario 1: Bad Merge Commit Auto-Deployed to Production

A pull request merged into `main` triggers a deployment pipeline and causes 500 errors.

1. Identify the offending merge commit on `main`:

   ```bash
   git fetch origin main
   git log --first-parent --oneline -n 10 origin/main
   ```

2. Create a rollback branch from `origin/main` (if branch protection blocks direct pushes) or revert directly on `main`:

   ```bash
   git switch -c revert/incident-482 origin/main
   git revert -m 1 --no-edit <merge-sha>
   git push -u origin revert/incident-482
   ```

3. Merge the rollback PR (fast-track CI if needed) and deploy the resulting `main` commit.

> [!IMPORTANT]
> If the rolled-back feature team plans to fix the bug and re-merge later, remind them of the re-merge rule in [`git revert` and Unmerging Changes](03-revert-and-unmerge.md): they must either revert the revert commit or rebase with `-f` so original commits are not silently skipped.

## Scenario 2: Broken Commit Buried Behind Subsequent Merges

The regression was introduced 12 commits ago, and newer unrelated commits have landed on top of it.

- **If the bad commit is isolated (no later edits to the same lines):**

  ```bash
  git revert --no-edit <bad-sha>
  ```

- **If multiple sequential commits (`A..B`) introduced the feature:**
  Revert the range in reverse chronological order into a single rollback commit:

  ```bash
  git revert --no-commit A^..B
  git commit -m "revert: disable broken cache layer (A..B)"
  ```

- **If `git revert` hits conflicts due to later commits:**
  Do not guess under pressure. Either revert the conflicting dependent commits together (`git revert --no-commit <newer> <older>`) or deploy the last known-good release tag while preparing a clean forward fix.

## Scenario 3: Accidental Force-Push Overwrote a Shared Branch

Someone ran `git push --force origin main` and wiped out recent commits.

1. **Locate the lost tip SHA:**
   - On the machine that ran the force-push: `git reflog show origin/main` or `git reflog`.
   - On a teammate's machine that fetched recently: `git rev-parse origin/main`.
   - On GitHub/GitLab: check the Activity/Events log, open PRs, or server-side reflog (`git ls-remote origin 'refs/pull/*'`).

2. **Restore the branch safely with `--force-with-lease`:**

   ```bash
   git fetch origin
   git push --force-with-lease origin <lost-sha>:main
   ```

   `--force-with-lease` verifies that `origin/main` has not received any *new* commits since your last `git fetch` before moving the pointer back to `<lost-sha>`.

## Scenario 4: Credential or Private Key Committed to `main`

An engineer accidentally commits `.env` or a cloud API key and pushes it to `main`.

> [!CAUTION]
> Running `git revert` or `git rm` does **not** purge a secret. The credential remains permanently readable in the commit object on `origin`, in every developer's clone, and in CI caches.

Follow this strict order of operations:

1. **Revoke and rotate the credential immediately** in the provider console (AWS, GCP, Stripe, GitHub, etc.). Assume it was scraped within seconds of pushing.
2. Remove the file from `HEAD` (`git rm --cached .env && echo ".env" >> .gitignore && git commit`).
3. Only if compliance requires purging the blob from Git history, run `git filter-repo --invert-paths --path .env` on a fresh mirror clone, coordinate a force-push (`--force-with-lease`), and have all collaborators re-clone.

## Runnable Incident Drill: Triage and Rollback

Practice finding a regression with `git bisect` and rolling it back cleanly with `git revert`:

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -b main
git config user.name "Dev"
git config user.email "dev@example.com"

echo "status=ok" > service.conf
git add service.conf
git commit -m "v1: healthy baseline"
good_sha=$(git rev-parse HEAD)

# Simulate 4 commits where commit #2 breaks the service
echo "feature=1" >> service.conf
git commit -am "feat: add metrics"

sed -i 's/status=ok/status=500/' service.conf
git commit -am "feat: refactor router"

echo "feature=2" >> service.conf
git commit -am "docs: update README"

echo "feature=3" >> service.conf
git commit -am "chore: bump version"

# Triage with bisect
git bisect start HEAD "$good_sha"
git bisect run grep -q "status=ok" service.conf
bad_sha=$(git rev-parse bisect/bad)
git bisect reset

echo "=== Found regression commit: $bad_sha ==="
git log -1 --oneline "$bad_sha"

# Roll back only the bad commit, keeping later commits intact
git revert --no-edit "$bad_sha"
echo "=== Service restored at HEAD ==="
cat service.conf
git log --oneline
```

This drill locates the exact breaking commit automatically, reverts only that commit without discarding subsequent work (`feat: add metrics`, `docs`, `chore`), and leaves `HEAD` healthy.

## Related Chapters

- [Deploying Hotfixes Without Merging Features](02-hotfixes-and-backports.md)
- [`git revert` and Unmerging Changes](03-revert-and-unmerge.md)
- [Theory: Cherry-Pick and Revert are Patches with New Hashes](00-theory.md)
