---
title: Automate Tasks with Actions
---

# Automate Tasks with Actions

GitHub Actions automates repository tasks by matching Git and GitHub events to YAML workflow files stored in `.github/workflows/`. Choosing what belongs in a workflow—and configuring triggers, permissions, and pinned action dependencies correctly—prevents both slow developer feedback loops and CI supply-chain exposure.

## Repository Layout and Automation Boundaries

Workflow definitions live exclusively in `.github/workflows/` on the default branch (or on the PR branch for `pull_request` / `push` events). Only `.yml` or `.yaml` files directly inside `.github/workflows/` are executed; subdirectories are ignored.

```text
.github/
├── dependabot.yml
└── workflows/
    ├── ci.yml          # PR & main validation (lint, test, build)
    ├── release.yml     # Tag-triggered builds and provenance
    └── nightly.yml     # Scheduled security scans
```

Not every check belongs in CI. Keep fast formatting checks (`gofmt`, `ruff format`) in local pre-commit hooks or editor-on-save, and reserve GitHub Actions for authoritative verification that must hold regardless of local developer tooling: full test suites, cross-platform builds, container scanning, and gated deployments.

## A Production-Ready Starter Workflow

A 2025–2026 baseline CI workflow enforces four invariants from day one: explicit minimal `permissions:`, `concurrency:` cancellation on PRs, `merge_group` support for GitHub Merge Queue, and SHA-pinned actions.

```yaml
name: CI

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]
  merge_group:
    types: [checks_requested]
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

jobs:
  test:
    name: Test
    runs-on: ubuntu-24.04
    timeout-minutes: 15
    steps:
      - name: Check out repository
        uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2

      - name: Set up Go
        uses: actions/setup-go@d35c59abb061a4a6fb18e82ac0862c26744d6ab5 # v5.5.0
        with:
          go-version-file: go.mod
          cache: true

      - name: Run unit tests
        run: go test -race ./...
```

### Trigger Selection Rules

- **`pull_request`**: Runs on PR open, synchronize (new commits), and reopen. Include `merge_group` alongside `pull_request` whenever the repository enables GitHub Merge Queue; otherwise, queued PRs stall waiting for status checks that never trigger.
- **`push`**: Restrict to protected branches (`branches: [main]`) or release tags (`tags: ['v*']`). Running `push` on all branches alongside `pull_request` executes every PR commit twice.
- **`workflow_dispatch`**: Enables manual execution from the GitHub UI or `gh workflow run ci.yml`, optionally accepting typed `inputs:`.

## Supply-Chain Hardening: Pinning Actions by Commit SHA

Referencing an action by a mutable major tag (`uses: actions/checkout@v4`) allows an upstream tag force-push—whether from a compromised maintainer account or a hijacked third-party repository—to execute arbitrary code inside your runner with access to `GITHUB_TOKEN` and repository secrets.

Pin every third-party action to its immutable 40-character Git commit SHA and append the version tag as a trailing comment for readability:

```yaml
- uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
```

Automate SHA updates with Dependabot in `.github/dependabot.yml`:

```yaml
version: 2
updates:
  - package-ecosystem: github-actions
    directory: /
    schedule:
      interval: weekly
```

> [!TIP]
> You can enforce SHA-pinning organization-wide in GitHub Enterprise or repository settings under **Actions → General → Actions permissions**, and verify workflows locally with `pinact` or `zizmor`.

## Least-Privilege `GITHUB_TOKEN` Permissions

Repositories created with legacy defaults may grant `GITHUB_TOKEN` read/write access to contents, packages, and pull requests. Declaring `permissions: contents: read` at the top level of the workflow drops all other scopes to `none`. When a specific job needs elevated access—such as commenting on a PR or publishing a container image—grant that scope on that job alone:

```yaml
permissions:
  contents: read

jobs:
  publish:
    runs-on: ubuntu-24.04
    permissions:
      contents: read
      packages: write
      id-token: write
    steps:
      - run: echo "Scoped only to this job"
```

## Common Failure Modes

- **Duplicate runs on branch pushes**: Configuring both `on: [push, pull_request]` without a `branches:` filter on `push` runs two identical workflows for every push to a PR branch.
- **Merge Queue hangs**: Enabling Merge Queue in branch protection while omitting `merge_group:` from the workflow triggers prevents required checks from reporting on merge-group commits.
- **Unpinned tag drift**: Using `@main` or `@v4` on third-party actions exposes CI to silent breaking changes or supply-chain compromise.
