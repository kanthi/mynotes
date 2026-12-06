---
title: Workflow Dependency Lockfiles with gh actions-lock
---

# Workflow Dependency Lockfiles with gh actions-lock

Pinning top-level `uses:` lines in `.github/workflows/` to 40-character commit SHAs protects direct dependencies, but it leaves a blind spot: **transitive actions**. A composite action or reusable workflow you pin by SHA can itself reference `uses: third-party/helper@v2` by mutable tag. Treating workflow dependencies like application packages—with a committed `.github/workflows/actions.lock` lockfile verified in CI—closes that gap while keeping workflow files readable.

## The Transitive Dependency Problem

Consider a workflow that pins a single composite action by commit SHA:

```yaml
# .github/workflows/ci.yml
steps:
  - uses: org/ci-setup@9f86d081884c7d659a2feaa0c55ad015a3bf4f1b # v1.4.0
```

If `org/ci-setup/action.yml` internally calls:

```yaml
# Inside org/ci-setup/action.yml
runs:
  using: 'composite'
  steps:
    - uses: external-vendor/cache-helper@v3
```

then every run of `ci.yml` still resolves the mutable `v3` tag at runtime. If `external-vendor/cache-helper` is compromised and `v3` is force-pushed, your SHA-pinned workflow executes the malicious code without any diff appearing in your repository.

## Installing and Initializing `gh actions-lock`

The official `github/gh-actions-lock` GitHub CLI extension walks `.github/workflows/`, resolves every `uses:` reference—including nested transitive actions and reusable workflows—and records the exact commit SHAs and repository owner IDs in `.github/workflows/actions.lock`.

```bash
# Authenticate gh first so API lookups use the 5,000 req/hr authenticated limit
gh auth status

# Install the official GitHub CLI extension
gh extension install github/gh-actions-lock

# Scan all workflows and generate .github/workflows/actions.lock
gh actions-lock

# Or onboard a single workflow file incrementally
gh actions-lock .github/workflows/ci.yml
```

> [!NOTE]
> Resolving tags to commit SHAs queries the GitHub API for each unique `owner/repo@ref`. Always run with an authenticated `gh` session (`GH_TOKEN` or `gh auth login`) so you do not hit the 60 req/hr unauthenticated rate limit.

## How `.github/workflows/actions.lock` Works

With `actions.lock` committed alongside your workflows, workflow YAML can retain readable tags (such as `actions/checkout@v4`) while the lockfile pins every direct and transitive dependency to its immutable commit SHA and repository owner ID:

1. **Auditable diffs on PRs**: Updating an action version produces a deterministic lockfile diff showing the exact upstream commit SHA change.
2. **Transitive visibility**: Unexpected new third-party repositories introduced by an upstream action update show up in the `actions.lock` diff before merge.
3. **Tag-mutation detection**: If an upstream tag is force-pushed to a different commit SHA after the lockfile was generated, verification flags the mismatch immediately.

To intentionally advance locked commits when upstream refs have moved, run:

```bash
gh actions-lock --relock
```

## Enforcing Lockfile Integrity in CI

A lockfile only protects production if pull requests fail when workflows reference unlocked actions or diverge from `.github/workflows/actions.lock`. Add a verification job using `--verify` (which validates against the GitHub API) and `--verify-local` (for fast offline pre-commit checks):

```yaml
# .github/workflows/lockfile-check.yml
name: Workflow Lockfile Check

on:
  pull_request:
    paths:
      - '.github/workflows/**'
      - '.github/actions/**'
  schedule:
    - cron: '0 6 * * 1' # Weekly check for upstream tag mutation

permissions:
  contents: read

jobs:
  verify-actions:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2

      - name: Install gh-actions-lock
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: gh extension install github/gh-actions-lock

      - name: Verify workflows against actions.lock
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: gh actions-lock --verify
```

Running `gh actions-lock --verify` on `pull_request` catches unlocked or mismatched references before merge, while the weekly `schedule` trigger detects whether any upstream tag recorded in `actions.lock` has been silently moved.

For local developer ergonomics, add a pre-commit hook that runs the offline check before pushing:

```bash
gh actions-lock --verify-local
```

## Updating Pinned Actions Safely

Combined with Dependabot's `github-actions` ecosystem, Dependabot automatically updates the corresponding entries in `.github/workflows/actions.lock` when it opens version-bump PRs:

```yaml
# .github/dependabot.yml
version: 2
updates:
  - package-ecosystem: 'github-actions'
    directory: '/'
    schedule:
      interval: 'weekly'
    groups:
      actions:
        patterns:
          - '*'
```

When reviewing a Dependabot PR or updating an action manually, verify the lockfile locally and inspect the diff before merging:

```bash
gh actions-lock
git diff .github/workflows/actions.lock
```

## Common Failure Modes

| Failure Mode | Cause | Remediation |
| :--- | :--- | :--- |
| API rate limit exceeded (`403`) | Running lockfile resolution without `GH_TOKEN` | Export `GH_TOKEN` or run `gh auth login` before resolving |
| CI fails with out-of-sync lockfile | Edited a workflow `uses:` line without re-running `gh actions-lock` | Run `gh actions-lock` locally (or `--verify-local` in pre-commit) and commit `actions.lock` |
| `--verify` fails on scheduled run | Upstream action maintainer moved or force-pushed a tag | Audit the upstream diff; run `gh actions-lock --relock` only if the new commit is legitimate |
| Private reusable workflow fails resolution | `GITHUB_TOKEN` in CI is scoped only to the current repository | Use a read-only GitHub App token for cross-repo resolution in orgs |
