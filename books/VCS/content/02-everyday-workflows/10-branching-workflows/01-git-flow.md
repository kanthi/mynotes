---
title: Git Flow
---

# Git Flow: The Classic Model

Published by Vincent Driessen in 2010, Git Flow defines a strict multi-branch topology built around scheduled, versioned software releases. It separates ongoing development (`develop`) from production-ready snapshots (`main`), and uses dedicated temporary branches for features, release stabilization, and emergency patches.

## The Five Branch Roles

Git Flow assigns a specific purpose and merge target to each branch category:

| Branch | Lifetime | Branched From | Merged Back Into | Purpose |
| --- | --- | --- | --- | --- |
| `main` | Permanent | — | — | Exact reflection of production / latest tagged release |
| `develop` | Permanent | `main` | — | Integration branch for the next planned release |
| `feature/*` | Temporary | `develop` | `develop` | New capabilities developed in isolation |
| `release/*` | Temporary | `develop` | `main` and `develop` | Version bumps, QA bugfixes, release stabilization |
| `hotfix/*` | Temporary | `main` | `main` and `develop` | Emergency production fixes bypassing unreleased `develop` work |

```text
main     ──●──────────────────────●────────●────────────▶
           │                      ▲        ▲ (v1.2.1)
           │                      │(v1.2.0)│
hotfix/1.2.1                      │   ●────┘
           │                      │   │    │
release/1.2.0                 ●───┴───┼────┼───▶ (merged to develop)
           │                 ╱        │    │
develop  ──●────●────●──────●─────────●────●────────────▶
                ╲   ╱
feature/auth     ●─●
```

## Complete Release and Hotfix Walkthrough

The following runnable script simulates a full Git Flow cycle: feature integration into `develop`, cutting `release/1.2.0`, handling an urgent `hotfix/1.2.1` on `main` while `release/1.2.0` is in flight, and back-merging both to `develop`.

```bash
#!/usr/bin/env bash
set -euo pipefail

rm -rf /tmp/gitflow-demo
git init -b main /tmp/gitflow-demo
cd /tmp/gitflow-demo
git config user.name "Demo Engineer"
git config user.email "demo@example.com"

# Initial production release v1.1.0
echo "version=1.1.0" > app.conf
echo "timeout=30" >> app.conf
git add app.conf
git commit -m "chore: initial release 1.1.0"
git tag -a v1.1.0 -m "Release 1.1.0"

# Create permanent develop branch
git switch -c develop

# 1. Feature work on feature/oauth
git switch -c feature/oauth develop
echo "oauth=enabled" > auth.conf
git add auth.conf
git commit -m "feat: add oauth config"

git switch develop
git merge --no-ff feature/oauth -m "Merge feature/oauth into develop"
git branch -d feature/oauth

# 2. Cut release/1.2.0 from develop
git switch -c release/1.2.0 develop
sed -i 's/1.1.0/1.2.0/' app.conf
git commit -am "chore: bump version to 1.2.0"

# 3. Urgent production bug hits v1.1.0 while release/1.2.0 is still in QA
git switch -c hotfix/1.1.1 main
sed -i 's/timeout=30/timeout=10/' app.conf
git commit -am "fix: reduce timeout to prevent hanging connections"

# Finish hotfix: merge to main, tag, AND back-merge to develop
git switch main
git merge --no-ff hotfix/1.1.1 -m "Merge hotfix/1.1.1 into main"
git tag -a v1.1.1 -m "Hotfix 1.1.1"

git switch develop
git merge --no-ff hotfix/1.1.1 -m "Back-merge hotfix/1.1.1 into develop"
git branch -d hotfix/1.1.1

# 4. Finish release/1.2.0: merge to main, tag, and back-merge to develop
git switch main
git merge --no-ff release/1.2.0 -m "Merge release/1.2.0 into main"
git tag -a v1.2.0 -m "Release 1.2.0"

git switch develop
git merge --no-ff release/1.2.0 -m "Back-merge release/1.2.0 into develop"
git branch -d release/1.2.0

git log --oneline --graph --decorate --all
```

Notice why `app.conf` is prone to conflicts during step 4: `hotfix/1.1.1` modified `timeout=10` on `main`, while `release/1.2.0` modified `version=1.2.0` in the same file. Three-way merge handles non-overlapping lines cleanly, but if both touch the version line or adjacent lines, the release engineer must resolve the conflict manually.

> [!NOTE]
> Git Flow conventionally passes `--no-ff` on merges so the commit graph preserves explicit feature, release, and hotfix groupings even when a fast-forward is possible.

## Where Git Flow Still Makes Sense

Git Flow was built for software with **explicit versioned releases and parallel support windows**, not continuous web delivery:

- **Mobile applications** (iOS/Android) waiting days for App Store / Play Store review while `develop` moves ahead.
- **Desktop software, firmware, and embedded systems** where customers run `v2.4.x` and `v2.5.x` simultaneously in the field.
- **Self-hosted enterprise appliances** with quarterly release trains and formal QA sign-off cycles.
- **Libraries or SDKs** maintaining security backports on older major versions.

## Why Git Flow Fails for Continuous Delivery

In 2020, Vincent Driessen updated the original Git Flow post with a note explicitly warning teams against using it for web applications and SaaS services. In continuous delivery environments, Git Flow introduces severe friction:

1. **Dual-branch drift**: `main` and `develop` diverge continuously. Engineers must remember which branch to target in Pull Requests, and `develop` frequently accumulates untested work that blocks `release/*` cuts.
2. **Forgotten back-merges**: If a `hotfix/*` is merged to `main` and someone forgets to back-merge it into `develop`, the production bug silently reappears in the very next release.
3. **CI/CD duplication**: Maintaining separate build, test, and deployment pipelines for `develop`, `release/*`, `hotfix/*`, and `main` doubles infrastructure complexity.
4. **Slow feedback loops**: Features sit on `develop` for weeks before reaching `main`, violating small-batch delivery principles.

> [!WARNING]
> If your team deploys a single version of a web service to production multiple times a week (or day), Git Flow's `develop` and `release/*` branches add ceremony without value. Use [GitHub Flow or Trunk-Based Development](02-github-flow-and-trunk.md) instead.

## Related Chapters

- [Theory: A Workflow is a Policy on Names, Not a Git Feature](00-theory.md) explains why branch count and lifetime drive integration risk.
- [GitHub Flow and Trunk-Based Development](02-github-flow-and-trunk.md) covers single-trunk alternatives.
- [Release Tags and Changelogs](08-release-tags-and-changelogs.md) details semantic versioning and tag automation.
