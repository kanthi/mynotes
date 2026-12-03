---
title: Choosing a Strategy
---

# Choosing a Strategy

Selecting a branching strategy is an engineering architecture decision, not an ideological choice. The right workflow minimizes integration friction while satisfying your actual release constraints, team structure, and compliance requirements.

## Strategy Decision Matrix

| Strategy | Best Fit | Branch Lifetime | CI/CD Prerequisite | Primary Risk |
| --- | --- | --- | --- | --- |
| **Trunk-Based Development (TBD)** | SaaS, APIs, continuous delivery, monorepos | < 24 hours | Fast automated CI (< 15 min) + feature flags | Broken `main` halts all engineers if reverts are slow |
| **GitHub Flow** | Web apps, microservices, small-to-mid teams | 1–5 days | PR status checks + automated deploy from `main` | Semantic conflicts at high merge rates without a merge queue |
| **Scaled TBD + Release Branches** | Mobile apps, on-prem/desktop software, SDKs | < 24h (features); weeks (release) | Automated CI + strict "fix `main` first, cherry-pick to release" | Forgetting to cherry-pick critical fixes |
| **Git Flow** | Scheduled enterprise releases, multi-version firmware | Weeks to months | Separate pipelines for `develop`, `release/*`, `main` | Merge-back drift and long integration delays |
| **Forking Workflow** | Open source, external contractors, inner-source | Days to weeks | Secret-isolated CI for untrusted PRs | Stale forks and rebase friction for contributors |

## Four Questions That Decide Your Strategy

1. **How many versions of the software run in production simultaneously?**
   - **One** (SaaS web app, internal API): Use **GitHub Flow** or **Trunk-Based Development**. Never maintain a `develop` branch.
   - **Multiple** (mobile app versions in the wild, customer-hosted enterprise versions `v2.1` and `v2.2`): Use **Scaled TBD with late-cut `release/*` branches**, or **Git Flow** if you have long formal QA freeze windows.

2. **How fast and reliable is your automated test suite?**
   - **< 10 minutes, high confidence**: You can merge to `main` multiple times a day (TBD / GitHub Flow).
   - **Hours of manual QA**: Short-lived trunk merges will overwhelm manual testers unless you decouple deployment from release with [Feature Flags](03-feature-flags.md) or use release stabilization branches.

3. **What is your merge rate on `main`?**
   - **1–15 PRs/day**: Standard PR checks + branch protection suffice.
   - **20+ PRs/day**: Add a **Merge Queue** (or Merge Train) to prevent semantic conflicts on `main`.

4. **Do all contributors share the same trust boundary?**
   - **Yes** (single engineering org): Branch directly in the shared repository.
   - **No** (open-source contributors, vendors): Enforce [The Forking Workflow](06-forking-workflow.md) with repository boundaries.

## Auditing Current Repository Health

Before changing workflows, measure how your repository behaves today. This runnable script inspects branch count, stale branches, and merge patterns in any local Git repo:

```bash
#!/usr/bin/env bash
set -euo pipefail

REPO="${1:-.}"
cd "$REPO"

echo "=== Branch Inventory ==="
TOTAL_REMOTE=$(git branch -r --no-merged HEAD 2>/dev/null | grep -cv 'HEAD' || true)
echo "Unmerged remote branches: $TOTAL_REMOTE"

echo ""
echo "=== Oldest 10 Unmerged Remote Branches ==="
git for-each-ref --sort=committerdate --format='%(committerdate:short) %(authorname) %(refname:short)' refs/remotes/origin \
  | grep -v 'origin/HEAD' | head -n 10

echo ""
echo "=== Recent 30-Day Integration Style (main) ==="
MERGES=$(git rev-list --merges --since="30 days ago" HEAD --count)
TOTAL=$(git rev-list --since="30 days ago" HEAD --count)
echo "Total commits (30d): $TOTAL | Merge commits (30d): $MERGES"
```

If you see dozens of unmerged remote branches older than 30 days, your team is accumulating integration inventory regardless of what workflow name is written in the README.

## Migrating Safely from Git Flow to Trunk-Based Development

Switching workflows mid-flight fails when teams rename branches without fixing release mechanics. Follow this four-step sequence:

1. **Automate CI on every PR first**: Ensure unit, integration, and lint checks run on every pull request in under 15 minutes before removing `develop`.
2. **Introduce feature flags for multi-day work**: Give engineers a way to merge incomplete features safely to `main` without exposing them in production.
3. **Freeze and retire `develop`**:
   - Cut one final release from `develop` to `main` (or fast-forward `main` to `develop` if `main` has no unmerged hotfixes).
   - Lock `develop` as read-only for 2 weeks, then delete it.
   - Update CI/CD pipelines so `main` builds and deploys to staging automatically.
4. **Replace `release/*` with tags (or cherry-pick-only release branches)**: For continuous SaaS, tag `main` on deploy. For versioned releases, cut `release/X.Y` from `main` only when stabilizing, and enforce "commit fix to `main` first, cherry-pick to `release/X.Y`."

> [!CAUTION]
> Never delete `develop` while unmerged commits exist on it that are absent from `main`. Verify with `git log main..develop --oneline` and merge or cherry-pick remaining work before retiring the branch.

## Related Chapters

- [Theory: A Workflow is a Policy on Names, Not a Git Feature](00-theory.md) establishes the first-principles metrics behind this matrix.
- [GitHub Flow and Trunk-Based Development](02-github-flow-and-trunk.md) details the target state for most modern teams.
- [Feature Flags and Deployment](03-feature-flags.md) covers the runtime mechanism required for short-lived branches.
