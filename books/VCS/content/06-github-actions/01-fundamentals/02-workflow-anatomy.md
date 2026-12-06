---
title: Workflow Anatomy
---

# Workflow Anatomy

A GitHub Actions workflow YAML file declares a top-level trigger configuration, global defaults, and a `jobs:` map that forms an execution DAG. Each job allocates an ephemeral runner, optionally starts sidecar service containers, and executes an ordered list of steps.

![GitHub Actions execution flow from trigger event through workflow YAML and ephemeral runner to artifacts](../../../images/diagram-vcs-github-actions-flow.svg)

## Top-Level Workflow Keys

| Key | Purpose | Production Guidance |
| :--- | :--- | :--- |
| `name` | Display name in the Actions UI | Keep concise; appears in required status check names |
| `run-name` | Dynamic per-run title using expressions | Useful for `workflow_dispatch` inputs or PR numbers |
| `on` | Event triggers and branch/path filters | Pair `pull_request` with `merge_group` for Merge Queue |
| `permissions` | Scopes `GITHUB_TOKEN` across all jobs | Set `contents: read` at top level; elevate per job |
| `env` | Workflow-wide environment variables | Avoid putting secrets here; pass secrets to specific steps |
| `defaults.run` | Default `shell` and `working-directory` | Set `working-directory` for monorepo subprojects |
| `concurrency` | Mutual exclusion and cancellation group | Cancel stale PR runs; serialize `deploy` runs |
| `jobs` | Map of job IDs to job definitions | Job IDs must match `[A-Za-z_][A-Za-z0-9_-]*` |

## Job Anatomy: Runners, Services, and Matrices

Each entry under `jobs:` defines an independent execution environment.

### Runner Selection and Containers

- `runs-on`: Selects a GitHub-hosted image (`ubuntu-24.04`, `ubuntu-24.04-arm`, `macos-15`, `windows-2022`) or a self-hosted runner label array (`[self-hosted, linux, x64]`).
- `container`: Runs all `run:` steps of the job inside a specified OCI image (for example `golang:1.24-bookworm`) rather than directly on the host VM.
- `services`: Launches sidecar Docker containers (such as PostgreSQL or Redis) on a shared bridge network, reachable by their service key hostname (`postgres:5432`) when running on the host, or by hostname inside `container:`.

### Matrix Strategies

`strategy.matrix` expands a single job definition into N parallel jobs—one per combination of axis values:

```yaml
strategy:
  fail-fast: false
  max-parallel: 4
  matrix:
    os: [ubuntu-24.04, ubuntu-24.04-arm]
    go: ['1.23', '1.24']
    exclude:
      - os: ubuntu-24.04-arm
        go: '1.23'
    include:
      - os: ubuntu-24.04
        go: '1.24'
        coverage: true
```

Setting `fail-fast: false` ensures a failure on one OS/version combination does not cancel sibling legs mid-test, giving complete diagnostic coverage across the matrix.

## Step Anatomy: `uses` vs `run`

A step either invokes a packaged action (`uses:`) or executes an inline shell script (`run:`).

- **`run:`**: Executes via `bash -eo pipefail {0}` by default on Linux/macOS runners (or `pwsh` on Windows). Always set `shell: bash` explicitly when targeting cross-platform consistency if Git Bash is available.
- **`uses:`**: Executes a local composite/container action (`./.github/actions/setup`), an external repository action (`owner/repo@<sha>`), or a Docker Hub image (`docker://alpine:3.21`).
- **`id:`**: Assigns an identifier so later steps can read outputs via `${{ steps.<id>.outputs.<key> }}`.
- **`continue-on-error: true`**: Allows a step to fail without failing the job; its outcome remains `failure` in `${{ steps.<id>.outcome }}` while `conclusion` becomes `success`.

## Annotated Multi-Job Workflow Example

The following workflow demonstrates `needs:`, `outputs:`, `services:` with health checks, matrix expansion, and a fan-in release gate:

```yaml
name: Build and Validate

on:
  pull_request:
    branches: [main]
  merge_group:
    types: [checks_requested]

permissions:
  contents: read

jobs:
  changes:
    name: Compute Build Metadata
    runs-on: ubuntu-24.04
    timeout-minutes: 5
    outputs:
      version: ${{ steps.meta.outputs.version }}
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
      - id: meta
        run: echo "version=${GITHUB_SHA::12}" >> "$GITHUB_OUTPUT"

  integration-test:
    name: Integration (${{ matrix.os }})
    needs: [changes]
    runs-on: ${{ matrix.os }}
    timeout-minutes: 15
    strategy:
      fail-fast: false
      matrix:
        os: [ubuntu-24.04, ubuntu-24.04-arm]
    services:
      postgres:
        image: postgres:17-alpine
        env:
          POSTGRES_PASSWORD: ci_password
          POSTGRES_DB: app_test
        ports:
          - 5432:5432
        options: >-
          --health-cmd pg_isready
          --health-interval 5s
          --health-timeout 3s
          --health-retries 5
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
      - name: Run integration suite
        env:
          DATABASE_URL: postgres://postgres:ci_password@localhost:5432/app_test?sslmode=disable
          BUILD_VERSION: ${{ needs.changes.outputs.version }}
        run: ./scripts/test-integration.sh

  gate:
    name: CI Gate
    needs: [changes, integration-test]
    if: ${{ !cancelled() }}
    runs-on: ubuntu-24.04
    timeout-minutes: 5
    steps:
      - name: Verify upstream jobs
        run: |
          if [[ "${{ needs.integration-test.result }}" != "success" ]]; then
            echo "Integration tests failed: ${{ needs.integration-test.result }}"
            exit 1
          fi
```

> [!NOTE]
> Using a single `gate` fan-in job as the sole required status check in branch protection lets you add, rename, or split matrix jobs in YAML without updating repository branch protection rules every time.

## Common Structural Failure Modes

- **Unhealthy `services:` race conditions**: Without `--health-cmd` in `services.<name>.options`, the job starts its first step as soon as the container process spawns—before PostgreSQL or Redis is listening on TCP.
- **Matrix artifact collisions**: Uploading an artifact with a static `name: binary` from a 4-leg matrix fails in `actions/upload-artifact@v4` because artifact names are immutable per run. Always include matrix axes: `name: binary-${{ matrix.os }}-${{ matrix.arch }}`.
- **Skipped downstream fan-in jobs**: A `gate` job with `needs: [a, b]` and no `if:` expression is skipped if `a` fails, causing GitHub branch protection to treat `gate` as `Skipped` (which passes!) unless you add `if: ${{ !cancelled() }}` and inspect `needs.*.result`.
