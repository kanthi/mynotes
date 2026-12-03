---
title: Hotfixes and Backports
---

# Deploying Hotfixes Without Merging Features

In production systems, `main` routinely accumulates unreleased feature commits while an older release branch (`release/v2.4`) or tag (`v2.4.0`) serves live traffic. When a critical bug surfaces in production, you must ship the fix to `v2.4.x` immediately without dragging half-finished features from `main` into the release.

## Upstream-First vs Hotfix-First Topologies

There are two standard workflows for shipping a hotfix. Both rely on `git cherry-pick -x` to keep `main` and release branches synchronized.

### 1. Upstream-First (Recommended Default)

Fix the bug on `main` first, verify CI, and then backport the fix commit to the release branch:

```text
main:         M0 (v2.4.0) --- F1 (unreleased) --- F2 (unreleased) --- H1 (fix)
                \                                                       |
release/v2.4:    \------------------------------------------------------ H1' (v2.4.1)
```

Why upstream-first is the 2025–2026 production standard:

- **Zero regression risk in the next release:** It is impossible to ship `v2.4.1` and accidentally omit the fix from `v2.5.0`.
- **Single source of review:** Reviewers inspect the fix on `main` once, and automated backport bots (or engineers) cherry-pick the approved commit to `release/v2.4`.

### 2. Hotfix-First (When `main` Has Diverged Too Far)

If `main` has undergone a major refactor and cannot accept a fast fix, branch directly from the production tag, ship the hotfix, and forward-port to `main`:

```bash
git switch -c hotfix/v2.4.1 v2.4.0
# commit fix H1
git switch release/v2.4
git merge --no-ff hotfix/v2.4.1
git tag -a v2.4.1 -m "Release v2.4.1: fix auth token expiry"

# Forward-port to main so the next release is not broken
git switch main
git cherry-pick -x v2.4.1
```

> [!WARNING]
> Hotfix-first workflows fail most often at the final step: under incident pressure, engineers tag `v2.4.1`, deploy it, and forget to forward-port to `main`. The next scheduled release (`v2.5.0`) then reintroduces the exact same production outage.

## Managing Multi-Version Backports

When maintaining multiple supported release lines (`release/v2.3`, `release/v2.4`), track which fixes have landed on each branch using `git cherry` and `-x` trailers.

```bash
# Show commits on main not yet backported to release/v2.4
git cherry -v release/v2.4 main
```

Every commit prefixed with `+` is missing from `release/v2.4`; every commit prefixed with `-` has an equivalent patch ID already applied on `release/v2.4`.

To inspect commits on `release/v2.4` that were backported via `cherry-pick -x`:

```bash
git log --grep="cherry picked from commit" --oneline release/v2.4
```

## Runnable Example: Upstream-First Hotfix and Patch Release

This script simulates `main` moving ahead with an unreleased feature, a production bug discovered on `v1.0.0`, fixing it on `main`, backporting cleanly to `release/v1.0`, and tagging `v1.0.1`.

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -b main
git config user.name "Dev"
git config user.email "dev@example.com"

cat <<'EOF' > auth.sh
#!/usr/bin/env bash
TOKEN_TTL=0  # bug: expires immediately
echo "ttl=$TOKEN_TTL"
EOF
chmod +x auth.sh
git add auth.sh
git commit -m "feat: initial auth service"
git tag -a v1.0.0 -m "Release v1.0.0"
git branch release/v1.0 v1.0.0

# Unreleased feature lands on main
echo "# experimental dashboard" > dashboard.txt
git add dashboard.txt
git commit -m "feat: unreleased dashboard"

# 1. Fix the bug on main first (upstream-first)
sed -i 's/TOKEN_TTL=0/TOKEN_TTL=3600/' auth.sh
git commit -am "fix: set default token TTL to 3600s"
fix_sha=$(git rev-parse HEAD)

# 2. Backport ONLY the fix to release/v1.0
git switch release/v1.0
git cherry-pick -x "$fix_sha"
git tag -a v1.0.1 -m "Release v1.0.1: fix token TTL"

echo "=== Files in v1.0.1 (no experimental dashboard) ==="
git ls-tree --name-only v1.0.1

echo "=== Commit message on release/v1.0 ==="
git log -1

echo "=== Verify backport status with git cherry ==="
git cherry -v release/v1.0 main
```

Notice two outputs in `git cherry -v release/v1.0 main`:
- `feat: unreleased dashboard` appears with `+` (not on `release/v1.0`).
- `fix: set default token TTL to 3600s` appears with `-` (matched by patch ID on `release/v1.0`).

## Failure Modes and Pitfalls

### Backporting Code That Depends on New APIs

If the fix on `main` calls a helper, configuration key, or database column introduced by an unreleased feature commit on `main`, `git cherry-pick -x` may apply with zero conflicts—yet fail compilation or tests on `release/v2.4`. Always run the full build and test suite on the release branch after cherry-picking.

### Adapted Backports Breaking `git cherry`

When a cherry-pick onto an older release branch requires manual edits to fit older APIs, the resulting commit has a different patch ID from the original commit on `main`. `git cherry` will continue to flag the original commit with `+`. Keep `-x <original-sha>` in the commit message so release managers can still audit backport coverage by commit hash.

> [!TIP]
> Never merge `release/v2.4` back into `main` after cherry-picking fixes onto it unless your release process explicitly supports reverse merges—merging a release branch into `main` can bring old version numbers, changelog edits, or release-only workarounds into `main`.

## Related Chapters

- [Cherry-Pick: Moving Commits Surgically](01-cherry-pick.md)
- [Real Production Emergency Scenarios](04-production-emergencies.md)
- [Tags](../07-stash-tags-cleanup/02-tags.md)
