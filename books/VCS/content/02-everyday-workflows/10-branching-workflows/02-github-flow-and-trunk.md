---
title: GitHub Flow and Trunk-Based
---

# GitHub Flow and Trunk-Based Development

Modern high-velocity engineering teams eliminate the `develop` branch entirely. Every developer integrates against a single source of truth—`main` (the trunk)—which is kept continuously releasable. GitHub Flow and Trunk-Based Development (TBD) share this foundation, differing primarily in branch lifetime, review gates, and how releases are stabilized.

## GitHub Flow

GitHub Flow is a lightweight branch-and-PR workflow designed for services that deploy continuously from `main`:

1. `main` is always deployable and protected by branch rulesets.
2. Create a descriptively named branch from `main` (`fix/rate-limit-header`, `feat/oauth-pkce`).
3. Commit and push regularly; open a Pull Request early for visibility and CI feedback.
4. Pass automated checks and peer review.
5. Merge into `main` and immediately deploy (or deploy from the branch to a canary environment right before merging, then merge to `main`).
6. Delete the topic branch automatically.

```text
main ──●─────────────●─────────●────▶ (every commit on main is deployable)
        ╲           ╱         ╱
feat/a   ●──●──●───●         ╱
              ╲             ╱
fix/b          ●──●────────●
```

### Squash-Merge vs. Rebase-Merge on `main`

Most teams using GitHub Flow configure `main` to allow only **Squash and merge** or **Rebase and merge**:

- **Squash and merge**: Collapses noisy `wip`, `fix typo`, and `address review` commits into a single atomic commit on `main`. Makes `git revert <sha>` trivial for rollbacks, at the cost of losing granular per-step commits.
- **Rebase and merge**: Replays clean, curated commits onto `main` with a linear history. Works best when contributors keep commits atomic (e.g., via `git rebase -i`).

## Trunk-Based Development (TBD)

Trunk-Based Development pushes integration frequency further by capping branch lifetimes to **hours, never weeks**:

- **Small teams (<10 developers)**: Engineers commit small, tested increments directly to `main` (or use ultra-short PRs lasting a few hours) backed by fast pre-commit and CI gates.
- **Scaled teams (10–1,000+ developers)**: Engineers open short-lived branches (<24 hours), pass automated CI + code review, and merge into `main`. Large multi-day features are hidden behind [Feature Flags](03-feature-flags.md) or built using **Branch by Abstraction** (introducing an interface, migrating callers incrementally, and removing the old implementation).

### Release Branches in Scaled TBD

When a product must ship versioned releases (mobile apps, on-prem binaries, scheduled SaaS trains) from a trunk, TBD uses **short-lived, late-cut release branches** rather than `develop`:

```text
main ──●──●──●──●──●──●──●──●──▶  (all fixes land here FIRST)
                 ╲     │
release/2.4       ●────▼──● (cherry-pick fix from main) ──▶ tag v2.4.1
```

> [!IMPORTANT]
> In TBD, bug fixes for a release branch are **committed to `main` first** and then `git cherry-pick`ed onto `release/2.4`. Never fix a bug only on the release branch and hope someone remembers to back-merge it; fixing on `main` first guarantees the bug cannot regress in `2.5`.

## Solving Semantic Conflicts with Merge Queues

At high commit rates, standard PR checks have a subtle race condition:

1. PR #101 branches from `main` at commit `A`. CI passes.
2. PR #102 branches from `main` at commit `A`. CI passes.
3. PR #101 merges into `main` (creating commit `B`), removing a deprecated helper function.
4. PR #102 (which calls that helper function in a different file) merges into `main` with **zero Git merge conflicts**.
5. `main` is now broken.

You can reproduce this locally in seconds:

```bash
#!/usr/bin/env bash
set -euo pipefail

rm -rf /tmp/semantic-conflict
git init -b main /tmp/semantic-conflict
cd /tmp/semantic-conflict
git config user.name "Demo"
git config user.email "demo@example.com"

cat <<'EOF' > math.sh
add_tax() { echo $(( $1 + 10 )); }
EOF
cat <<'EOF' > checkout.sh
source ./math.sh
test "$(add_tax 100)" -eq 110
EOF
git add math.sh checkout.sh
git commit -m "init: math and checkout"

# PR 1 renames add_tax -> apply_tax and updates checkout.sh
git switch -c pr-1 main
sed -i 's/add_tax/apply_tax/g' math.sh checkout.sh
git commit -am "refactor: rename add_tax to apply_tax"

# PR 2 adds billing.sh calling add_tax (branches from original main)
git switch -c pr-2 main
cat <<'EOF' > billing.sh
source ./math.sh
test "$(add_tax 50)" -eq 60
EOF
git add billing.sh
git commit -m "feat: add billing check"

# Both PRs pass their tests independently!
bash checkout.sh
bash billing.sh

# Merge both into main: Git reports ZERO merge conflicts
git switch main
git merge --no-ff pr-1 -m "Merge PR 1"
git merge --no-ff pr-2 -m "Merge PR 2"

# Yet main is now broken:
bash billing.sh || echo "BROKEN MAIN: add_tax no longer exists!"
```

In 2025–2026 production pipelines, **Merge Queues** (GitHub Merge Queue, GitLab Merge Trains, Mergify) solve this automatically. Instead of merging PRs directly, the queue creates a speculative temporary branch combining `main` + PR #101 + PR #102, runs CI on the combined state, and only fast-forwards `main` if the combined build is green.

## Failure Modes

- **"Trunk-Based in name only"**: Teams claim TBD because they have one `main` branch, but developers keep feature branches open for 2–3 weeks. Integration pain remains identical to Git Flow.
- **Broken `main` tolerance**: If `main` breaks and stays red for hours, every developer's rebase or merge queue stalls. Enforce a strict "revert first, debug in a branch" culture.
- **Review latency**: Short-lived branches (<24h) fail if PRs sit unreviewed for 3 days. Pair TBD with small PRs (<300 lines), clear SLAs on reviews, and [Stacked Changes](07-stacked-changes.md) when work must be split across dependent PRs.

## Related Chapters

- [Feature Flags and Deployment](03-feature-flags.md) explains how incomplete work safely lands on `main`.
- [Stacked Changes](07-stacked-changes.md) shows how to break large features into small, reviewable dependent PRs.
- [Git Flow: The Classic Model](01-git-flow.md) contrasts single-trunk workflows with multi-branch release models.
