---
title: Real-World Scenario Playbook
---

# Real-World Scenario Playbook

Each runbook below addresses a high-frequency production or repository incident using a structured triage path: **Symptom**, **Root Cause**, **Immediate Triage**, **Safe Resolution**, and **Prevention**.

## Scenario 1: Secret Committed and Pushed to a Remote Branch

- **Symptom:** A secret scanner (`gitleaks`, GitHub Secret Scanning) alerts on an API key, private key, or token committed to a repository.
- **Root Cause:** Credentials were committed in plaintext and pushed to a shared ref.
- **Immediate Triage:**
  1. **Revoke and rotate the credential immediately.** Assume any secret pushed to a remote (even a private repo) is compromised; rewriting Git history alone does not un-leak a fetched commit.
  2. Identify all refs containing the commit:

```bash
git branch -a --contains <leaked-commit-sha>
```

- **Safe Resolution:**
  1. Create a fresh mirror clone so local worktrees and stashes are not corrupted.
  2. Purge the file or literal secret across all branches and tags using `git-filter-repo` (never legacy `git filter-branch`):

```bash
git clone --mirror git@github.com:acme/service.git service-clean.git
cd service-clean.git

# Option A: remove an entire accidentally committed file
git filter-repo --invert-paths --path config/prod.env

# Option B: redact a specific secret string across all commits
printf 'AKIAIOSFODNN7EXAMPLE==>REDACTED_KEY\n' > /tmp/replacements.txt
git filter-repo --replace-text /tmp/replacements.txt

# Force-push rewritten refs and tags to origin
git push --force --all
git push --force --tags
```

  3. Instruct all collaborators to re-clone or run `git fetch origin && git reset --hard origin/<branch>` (never `git pull`, which merges the old secret-bearing history back in).
- **Prevention:** Enable platform push protection, add `gitleaks` as a pre-commit hook and required CI check, and migrate CI/CD secrets to OIDC federation.

## Scenario 2: Lost Commits After `git reset --hard` or Deleted Branch

- **Symptom:** Local commits disappeared after running `git reset --hard HEAD~3` or `git branch -D feature/auth`.
- **Root Cause:** The branch pointer moved or was deleted, leaving the commit objects unreferenced (dangling) in `.git/objects` until garbage collection expires them (default 30–90 days).
- **Immediate Triage:** Inspect the local reference log (`reflog`):

```bash
git reflog --date=relative -n 20
```

- **Safe Resolution:** Create a recovery branch directly at the target SHA from the reflog output:

```bash
# Restore to a new branch without risking current working tree state
git switch -c recover-auth HEAD@{2}
```

If the commits were never attached to a branch (for example, lost during a failed rebase or stash drop) and no longer appear in `git reflog`, scan dangling commits:

```bash
git fsck --lost-found --no-dangling | head -n 20
git log --oneline $(git fsck --unreachable --no-reflogs | awk '/commit/ {print $3}')
```

- **Prevention:** Use `git reset --keep` or `git switch -c backup/wip` before destructive history operations.

## Scenario 3: Rebase With Repeated Merge Conflicts

- **Symptom:** Rebasing a 20-commit feature branch onto `main` forces you to resolve the same conflict repeatedly at every commit.
- **Root Cause:** `git rebase` replays each commit sequentially; an early refactor in `main` conflicts with multiple downstream commits in the feature branch.
- **Immediate Triage:** Abort the messy rebase if you need to reset cleanly:

```bash
git rebase --abort
```

- **Safe Resolution:** Enable `rerere` (Reuse Recorded Resolution) so Git records how you resolve a conflict once and automatically applies that resolution to subsequent commits:

```bash
git config --global rerere.enabled true
git config --global merge.conflictStyle zdiff3
git rebase origin/main
```

After the rebase finishes, verify that no unintended changes slipped in compared to the pre-rebase branch:

```bash
git range-diff origin/main@{1}..feature@{1} origin/main..feature
```

> [!TIP]
> If a feature branch has 30+ commits touching heavily refactored files, squash the local feature commits into 2–3 logical commits (`git rebase -i`) *before* rebasing onto `main`, or use `git merge origin/main` if team policy permits merge commits.

- **Prevention:** Keep feature branches short-lived (1–2 days) and enable `rerere.enabled = true` globally.

## Scenario 4: Automated Regression Hunting With `git bisect`

- **Symptom:** A bug or performance regression appeared somewhere in the last 150 commits on `main`.
- **Root Cause:** Manual `git log` inspection across 150 commits is slow and error-prone.
- **Immediate Triage:** Verify a deterministic test command or script that exits `0` on pass and non-zero (`1`–`124`, `126`–`127`) on failure (exit `125` tells `bisect` to skip an unbuildable commit).
- **Safe Resolution:**

```bash
git bisect start
git bisect bad HEAD
git bisect good v2.10.0

# Let Git binary-search the DAG automatically (~8 steps for 150 commits)
git bisect run go test ./pkg/auth -run TestTokenExpiry

# Clean up and return HEAD to original branch after inspecting the culprit commit
git bisect reset
```

- **Prevention:** Keep every commit on `main` buildable and tested via required PR status checks so `git bisect run` never hits `125` skip states.

## Scenario 5: Large Binary Bloating `.git/objects/pack`

- **Symptom:** `git clone` takes minutes and `.git` exceeds several gigabytes after build artifacts or datasets were committed and later deleted with `git rm`.
- **Root Cause:** `git rm` removes the file from `HEAD` and future commits, but the compressed blob remains permanently in historical commits inside `.git/objects/pack`.
- **Immediate Triage:** Locate the largest blobs in history:

```bash
git rev-list --objects --all \
  | git cat-file --batch-check='%(objecttype) %(objectname) %(objectsize) %(rest)' \
  | awk '$1=="blob" {print $3, $2, $4}' \
  | sort -nr | head -n 15
```

- **Safe Resolution:** Strip blobs exceeding a threshold (for example, 10 MiB) from history in a fresh mirror clone:

```bash
git clone --mirror git@github.com:acme/repo.git repo-trim.git
cd repo-trim.git
git filter-repo --strip-blobs-bigger-than 10M
git push --force --all
```

- **Prevention:** Add build output directories to `.gitignore`, track large assets with Git LFS (`git lfs track "*.onnx"`), and enforce a CI file-size check on PRs.

## Scenario 6: Argo CD Stuck in `OutOfSync` / `Progressing` Oscillation

- **Symptom:** An Argo CD `Application` with `selfHeal: true` repeatedly syncs every 3 minutes, immediately reverting to `OutOfSync`.
- **Root Cause:** Either a Kubernetes mutating webhook (Istio, Vault, Kyverno) injects fields absent from Git, or Argo Rollouts is actively mutating `HTTPRoute` / `VirtualService` canary weights that Argo CD tries to reset.
- **Immediate Triage:** Inspect the exact diff Argo CD sees:

```bash
argocd app diff payments-checkout --refresh
```

- **Safe Resolution:** Configure `ignoreDifferences` on the `Application` for the controller-owned fields, and enable `RespectIgnoreDifferences=true` in `syncOptions`:

```yaml
spec:
  syncPolicy:
    syncOptions:
      - RespectIgnoreDifferences=true
  ignoreDifferences:
    - group: gateway.networking.k8s.io
      kind: HTTPRoute
      jqPathExpressions:
        - .spec.rules[].backendRefs[].weight
```

- **Prevention:** Never manage traffic-router weights in both Git and Argo Rollouts simultaneously without `ignoreDifferences`.

## Scenario 7: Canary `Rollout` Stuck in `Degraded` After Failed Deployment

- **Symptom:** `kubectl argo rollouts get rollout checkout-api -n payments` shows `Degraded` (`RolloutAborted`), and syncing the same broken commit in Argo CD does not recover it.
- **Root Cause:** An `AnalysisRun` failed or an operator ran `abort`, shifting 100% traffic back to `stableRS`. Rollouts intentionally stays `Degraded` to block re-promoting the failed revision.
- **Immediate Triage:** Inspect the failed `AnalysisRun` measurements and pod logs:

```bash
kubectl argo rollouts get rollout checkout-api -n payments
kubectl get analysisrun -n payments --sort-by=.metadata.creationTimestamp
kubectl describe analysisrun <failed-run-name> -n payments
```

- **Safe Resolution:**
  1. If the failure was caused by a transient downstream outage (and the image itself is healthy), retry the rollout:

```bash
kubectl argo rollouts retry rollout checkout-api -n payments
```

  2. If the image has a bug, revert the image tag commit in Git (`git revert <bad-sha> && git push`) so Argo CD syncs the known-good `spec.template` hash and clears the `Aborted` condition cleanly.
- **Prevention:** Calibrate `AnalysisTemplate` `failureLimit` and `inconclusiveLimit` against real traffic volume, and always test rollouts in a staging cluster with synthetic load.
