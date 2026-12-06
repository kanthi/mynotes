---
title: Reuse, Matrix, Cache, Secrets
---

# Reuse, Matrix, Cache, Secrets

Scaling GitHub Actions across dozens of services without duplicating YAML requires four mechanisms working together: **reusable workflows** for job-level orchestration, **matrix strategies** for parallelizing across targets, **caching** for avoiding redundant downloads and compilation, and **OIDC-backed secrets** for credential-free authentication.

## Reusable Workflows vs. Composite Actions

Both mechanisms eliminate copy-pasted YAML, but they operate at different levels of the runner hierarchy:

| Dimension | Composite Action | Reusable Workflow (`workflow_call`) |
| :--- | :--- | :--- |
| Granularity | Single step inside a caller's job | One or more full jobs with their own runners |
| Secrets | Cannot read `secrets` context directly; must pass via `inputs` | Accepts `secrets:` explicitly or via `secrets: inherit` |
| Environments & Approvals | Shares caller job's environment | Can target deployment `environment:` with protection rules |
| Matrix & Concurrency | Runs inside caller's matrix | Defines its own `strategy.matrix` and `concurrency` |
| Log Visibility | Collapsed under one step in caller job | Separate jobs in the workflow run UI |

Use a **composite action** for a reusable sequence of steps (such as setting up a toolchain and running a linter). Use a **reusable workflow** when you want to standardize an entire CI pipeline—lint, test, build, and deploy—across repositories.

### Defining and Calling a Reusable Workflow

A reusable workflow declares `on: workflow_call` with typed `inputs`, `outputs`, and `secrets`:

```yaml
# .github/workflows/reusable-go-ci.yml
name: Reusable Go CI

on:
  workflow_call:
    inputs:
      go-version:
        type: string
        default: '1.24'
      working-directory:
        type: string
        default: '.'
    outputs:
      artifact-digest:
        description: 'SHA-256 digest of built binary'
        value: ${{ jobs.build.outputs.digest }}
    secrets:
      REGISTRY_TOKEN:
        required: false

permissions:
  contents: read

jobs:
  test:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: ${{ inputs.working-directory }}
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
      - uses: actions/setup-go@d35c59abb061a4a6fb18e82ac0862c26744d6ab5 # v5.5.0
        with:
          go-version: ${{ inputs.go-version }}
      - run: go test -race ./...

  build:
    needs: test
    runs-on: ubuntu-latest
    outputs:
      digest: ${{ steps.pkg.outputs.digest }}
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
      - uses: actions/setup-go@d35c59abb061a4a6fb18e82ac0862c26744d6ab5 # v5.5.0
        with:
          go-version: ${{ inputs.go-version }}
      - id: pkg
        run: |
          CGO_ENABLED=0 go build -o app ./cmd/app
          echo "digest=$(sha256sum app | awk '{print $1}')" >> "$GITHUB_OUTPUT"
```

The caller workflow invokes it as a job using `uses:`:

```yaml
# .github/workflows/ci.yml
name: Service CI

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  ci:
    uses: org/platform-workflows/.github/workflows/reusable-go-ci.yml@a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2
    with:
      go-version: '1.24'
```

> [!IMPORTANT]
> Permissions in a reusable workflow are the **intersection** of what the caller grants and what the callee requests. If the caller sets `permissions: contents: read` and the callee requests `packages: write`, the callee still only receives `contents: read`. Always declare required permissions on the caller's job or workflow.

## Matrix Builds and Dynamic Fan-Out

A `strategy.matrix` expands a single job definition into up to 256 parallel job executions per workflow run.

```yaml
jobs:
  test:
    runs-on: ${{ matrix.os }}
    strategy:
      fail-fast: false
      max-parallel: 4
      matrix:
        os: [ubuntu-latest, macos-latest]
        go: ['1.23', '1.24']
        exclude:
          - os: macos-latest
            go: '1.23'
        include:
          - os: ubuntu-latest
            go: '1.24'
            race: '-race'
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
      - uses: actions/setup-go@d35c59abb061a4a6fb18e82ac0862c26744d6ab5 # v5.5.0
        with:
          go-version: ${{ matrix.go }}
      - run: go test ${{ matrix.race }} ./...
```

Key controls:
- **`fail-fast: false`**: Prevents one failing OS/version combination from canceling the remaining combinations. Use `false` for compatibility matrices so you see all failures in a single run; use `true` (the default) when fast feedback and runner-minute savings matter more.
- **`max-parallel`**: Caps concurrent jobs from the matrix, protecting shared external databases, rate-limited APIs, or self-hosted runner pools.

### Dynamic Matrices from a Planner Job

In monorepos, a static matrix tests unaffected packages. A planner job can inspect changed paths and emit a JSON array for downstream fan-out using `fromJSON()`:

```yaml
jobs:
  plan:
    runs-on: ubuntu-latest
    outputs:
      services: ${{ steps.detect.outputs.services }}
      has-changes: ${{ steps.detect.outputs.has_changes }}
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
        with:
          fetch-depth: 0
      - id: detect
        run: |
          changed=$(git diff --name-only origin/main...HEAD | awk -F/ '/^services\// {print $2}' | sort -u | jq -R -s -c 'split("\n")[:-1]')
          echo "services=${changed}" >> "$GITHUB_OUTPUT"
          echo "has_changes=$([[ "$changed" != "[]" ]] && echo true || echo false)" >> "$GITHUB_OUTPUT"

  test-service:
    needs: plan
    if: needs.plan.outputs.has-changes == 'true'
    runs-on: ubuntu-latest
    strategy:
      matrix:
        service: ${{ fromJSON(needs.plan.outputs.services) }}
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
      - run: make -C "services/${{ matrix.service }}" test
```

## Caching Strategy and Scope Rules

`actions/cache@v4` (and built-in caching in `actions/setup-node`, `actions/setup-go`, `actions/setup-python`, and `Swatinem/rust-cache`) stores build dependencies in GitHub's cache service, capped at **10 GB per repository** with least-recently-used (LRU) eviction and a 7-day inactivity TTL.

```yaml
- uses: actions/cache@5a3ec84eff668545956fd18022155c47e6be4a68 # v4.2.3
  with:
    path: |
      ~/.cache/go-build
      ~/go/pkg/mod
    key: ${{ runner.os }}-go-${{ hashFiles('**/go.sum') }}
    restore-keys: |
      ${{ runner.os }}-go-
```

### Cache Scoping and Poisoning Boundaries

GitHub enforces strict branch isolation on caches:

1. A job on branch `feature/x` can read caches created on `feature/x`, the base branch of its PR, or the default branch (`main`).
2. A job on `feature/x` **cannot** overwrite or pollute caches scoped to `main`.
3. Sibling PR branches (`feature/a` and `feature/b`) cannot read each other's caches.

> [!CAUTION]
> Never use `actions/cache` inside a `pull_request_target` workflow that checks out untrusted PR code. Because `pull_request_target` executes in the base branch context, a malicious PR could write poisoned binaries into the `main` cache key, compromising future builds on `main`.

## Secrets and OIDC Federation

Static cloud credentials (`AWS_ACCESS_KEY_ID`, `GCP_SA_KEY`) stored as repository secrets create rotation overhead and blast-radius risk. Modern pipelines replace long-lived secrets with **OpenID Connect (OIDC)** federation: the runner requests a short-lived signed JWT from GitHub's OIDC provider (`id-token: write`) and exchanges it with AWS STS, GCP Workload Identity, or Azure AD for temporary credentials scoped to the exact repository, branch, or environment.

```yaml
permissions:
  id-token: write
  contents: read

jobs:
  deploy:
    runs-on: ubuntu-latest
    environment: production
    steps:
      - uses: aws-actions/configure-aws-credentials@ececac1a45f3b08a01d2dd070d28d111c5fe6722 # v4.1.0
        with:
          role-to-assume: arn:aws:iam::123456789012:role/github-prod-deploy
          aws-region: us-east-1
```

On the cloud IAM side, lock the trust policy's `sub` claim to a specific repository and environment—for example `repo:org/service:environment:production`—so a pull request or feature branch cannot assume the production role even if someone modifies a workflow file on a branch.

### Secret Handling Rules

- **Avoid `secrets: inherit` with external reusable workflows**: Only pass the specific secrets a callee needs so a compromised third-party workflow cannot read unrelated deployment keys.
- **Masking is string-based**: GitHub masks exact secret values in logs, but base64-encoding, JSON-escaping, or splitting a secret bypasses masking. Never `echo` transformed secrets.
- **Fork PRs receive no secrets**: Workflows triggered by `pull_request` from a fork run with a read-only `GITHUB_TOKEN` and empty `secrets` context by design.

## Common Failure Modes

| Failure Mode | Cause | Remediation |
| :--- | :--- | :--- |
| Reusable workflow fails with `Resource not accessible` | Caller's `permissions:` block is stricter than callee's | Grant the required permissions in the caller workflow or job |
| `fromJSON` matrix fails with syntax error | Planner job returned empty string instead of `[]` | Always emit valid JSON (`[]`) and guard downstream job with `if:` |
| Cache hit rate near 0% | Cache key includes `${{ github.sha }}` or unhashed timestamps | Key strictly on OS + `hashFiles('**/lockfile')`; use `restore-keys` for prefix fallback |
| Cache eviction thrashing | Monorepo or matrix exceeds 10 GB repo limit | Cache only package caches, not full `target/` build directories, or split per-OS keys carefully |
| OIDC `AssumeRole` rejected | Cloud trust policy `sub` doesn't match `environment:` or `ref` | Print/verify expected `sub` format (`repo:ORG/REPO:environment:ENV` when `environment:` is set) |
