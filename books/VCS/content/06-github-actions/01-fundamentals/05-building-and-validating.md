---
title: Building and Validating Code
---

# Building and Validating Code

A production CI validation pipeline orders checks by cost and feedback speed, caches immutable dependencies safely, passes build outputs across jobs via artifacts rather than shared caches, and reports test and security results cleanly back to pull requests without deadlocking branch protection.

## Ordering Validation Stages for Fast Feedback

Structure the job DAG so cheap deterministic checks fail in seconds before expensive matrix builds or integration suites allocate runners:

1. **Stage 1 (Parallel, < 2 min)**: YAML/schema linting, static formatting, `go vet` / `ruff` / `eslint`, and unit tests.
2. **Stage 2 (Fan-out, 3–10 min)**: Cross-OS/architecture matrix tests, database-backed integration tests, and container image builds.
3. **Stage 3 (Fan-in Gate)**: Single required status check job (`gate`) plus SARIF security report uploads and artifact attestation.

## Dependency Caching (`actions/cache@v4`)

Most language setup actions (`actions/setup-go`, `actions/setup-node`, `actions/setup-python`, `Swatinem/rust-cache`) integrate caching directly. When configuring `actions/cache@v4` manually, design keys around OS, toolchain version, and lockfile hashes:

```yaml
- name: Cache Cargo dependencies
  uses: actions/cache@5a3ec84eff668545956fd18022155c47e93e2684 # v4.2.3
  with:
    path: |
      ~/.cargo/bin/
      ~/.cargo/registry/index/
      ~/.cargo/registry/cache/
      target/
    key: ${{ runner.os }}-cargo-${{ hashFiles('**/Cargo.lock') }}
    restore-keys: |
      ${{ runner.os }}-cargo-
```

### Cache Scoping and Eviction Rules

- **Scope**: A workflow on branch `feature/x` can read caches created on `feature/x`, its base branch, or the default branch (`main`). It **cannot** read caches created by sibling PR branches.
- **Immutability**: Once a cache key is written, it cannot be overwritten. Never use a static key without a lockfile hash, or the cache will freeze permanently at its initial state.
- **Eviction**: Repositories are capped at **10 GB** total cache storage; GitHub evicts the least-recently-used entries automatically once exceeded, and unused caches expire after 7 days.

## Passing Build Outputs with Artifacts (`v4`)

Use `actions/upload-artifact@v4` and `actions/download-artifact@v4` to move compiled binaries, test reports, and SBOMs between jobs in the same run. In `v4`, artifacts are immutable and uploaded directly to Azure Blob Storage for immediate availability.

```yaml
jobs:
  build:
    runs-on: ubuntu-24.04
    strategy:
      matrix:
        target: [linux-amd64, linux-arm64]
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
      - run: ./scripts/build.sh "${{ matrix.target }}"
      - uses: actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02 # v4.6.2
        with:
          name: dist-${{ matrix.target }}
          path: dist/app-${{ matrix.target }}
          retention-days: 7
          if-no-files-found: error

  package:
    needs: [build]
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093 # v4.2.1
        with:
          pattern: dist-*
          path: dist/
          merge-multiple: true
```

Setting `if-no-files-found: error` prevents a silent empty-artifact upload when a build script changes its output directory.

## Container Image Builds with Buildx and GHA Cache

When building OCI images in CI, use Docker Buildx with the GitHub Actions cache backend (`type=gha`) so Docker layer caching persists across ephemeral runners:

```yaml
- name: Set up Docker Buildx
  uses: docker/setup-buildx-action@b5ca514318bd6ebac0fb2aedd5d36ec1b5c232a2 # v3.10.0

- name: Build and verify container image
  uses: docker/build-push-action@14487ce63c7a62a4a324573594756029b867f65b # v6.16.0
  with:
    context: .
    push: false
    load: true
    tags: app:ci-${{ github.sha }}
    cache-from: type=gha
    cache-to: type=gha,mode=max
```

> [!TIP]
> On PRs, set `push: false` and `load: true` to validate the `Dockerfile` and run container smoke tests locally on the runner without pushing untrusted PR images to your registry.

## Path Filtering Without Deadlocking Required Checks

Using `on.pull_request.paths` to skip CI on documentation-only PRs breaks GitHub branch protection if that workflow's job is a **Required Status Check**: GitHub waits indefinitely for the skipped check to report.

Instead, always trigger the workflow and use `dorny/paths-filter` inside a lightweight `changes` job, letting a final `gate` job succeed immediately when code paths were untouched:

```yaml
jobs:
  changes:
    runs-on: ubuntu-24.04
    outputs:
      backend: ${{ steps.filter.outputs.backend }}
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
      - uses: dorny/paths-filter@de90cc6fb38fc0963ad72b210f1f284cd68cea36 # v3.0.2
        id: filter
        with:
          filters: |
            backend:
              - 'cmd/**'
              - 'internal/**'
              - 'go.*'

  test-backend:
    needs: [changes]
    if: ${{ needs.changes.outputs.backend == 'true' }}
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
      - run: go test ./...

  gate:
    needs: [changes, test-backend]
    if: ${{ !cancelled() }}
    runs-on: ubuntu-24.04
    steps:
      - run: |
          if [[ "${{ needs.test-backend.result }}" == "failure" ]]; then
            exit 1
          fi
```

## Common Build & Validation Failure Modes

- **Cache thrashing from `type=gha,mode=max`**: Multi-stage Dockerfiles with large intermediate layers can quickly exhaust the 10 GB repository cache limit and evict language dependency caches. Scope `cache-to: type=gha,scope=docker-${{ github.ref_name }}` or prune aggressively.
- **Stale `node_modules` / `target/` restoration**: Caching build output directories (`target/`, `.next/cache`) alongside source changes can occasionally surface stale incremental artifacts; provide a `workflow_dispatch` boolean input to bypass cache keys when needed.
- **Unreported test failures on `continue-on-error`**: If you upload JUnit/SARIF reports after a test step, ensure the upload step uses `if: ${{ !cancelled() }}` and the test step itself still fails the job (do not set `continue-on-error: true` on the test step).
