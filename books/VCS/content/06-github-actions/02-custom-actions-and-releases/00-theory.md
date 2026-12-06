---
title: Theory
---

# Theory: Composite, JS, and Container Actions are Functions

A custom GitHub Action packages a reusable CI capability behind a typed interface (`action.yml`) with declared `inputs:`, `outputs:`, and an execution runtime (`runs.using`). Just as software functions encapsulate logic behind parameters and return values, custom actions eliminate copy-pasted YAML steps across repositories while keeping execution details versioned and testable.

## The `action.yml` Function Signature

Every custom action—regardless of runtime—exposes the same contract at the repository root (or inside `.github/actions/<name>/action.yml` for repo-local actions):

```yaml
name: Setup Project Toolchain
description: Install pinned CLI tools and configure caching
inputs:
  version:
    description: Toolchain version to install
    required: true
  cache:
    description: Enable dependency caching
    required: false
    default: 'true'
outputs:
  bin-path:
    description: Absolute path to installed binary
    value: ${{ steps.install.outputs.bin-path }}
runs:
  # composite | node20 | node24 | docker
  using: composite
  steps:
    - id: install
      shell: bash
      run: echo "bin-path=/usr/local/bin/tool" >> "$GITHUB_OUTPUT"
```

## Comparing the Three Action Runtimes

GitHub Actions supports three distinct `runs.using` execution models, each trading off startup latency, OS portability, and dependency isolation:

| Dimension | Composite (`composite`) | JavaScript (`node20` / `node24`) | Container (`docker`) |
| :--- | :--- | :--- | :--- |
| **Execution Host** | Runner host OS | Runner's built-in Node.js runtime | Isolated OCI container on Linux |
| **OS Support** | Linux, macOS, Windows (depends on `shell:`) | Linux, macOS, Windows | **Linux runners only** |
| **Startup Overhead** | ~0 ms (inline step expansion) | ~50–150 ms | Seconds (image pull) to minutes (`Dockerfile` build) |
| **Dependencies** | Relies on tools pre-installed on runner | Bundled JS (`@actions/core`, `@actions/exec`) | Full OS package control inside image |
| **Step Reuse (`uses:`)** | Can call other actions directly | No (calls Node APIs / `exec`) | No (runs container entrypoint) |

### 1. Composite Actions (`using: composite`)

Composite actions expand a sequence of `run:` and `uses:` steps inline inside the caller's job. They are the simplest way to standardize multi-step boilerplate (checkout + setup + auth + lint).

Key constraints:
- **Mandatory `shell:`**: Every `run:` step inside a composite action must explicitly declare `shell:` (e.g., `shell: bash`), because composite actions do not inherit `defaults.run.shell` from the caller workflow.
- **Output mapping**: `outputs.<name>.value` is required on composite actions to forward `${{ steps.<id>.outputs.<key> }}` back to the caller.

### 2. JavaScript / Node Actions (`using: node20` / `node24`)

JavaScript actions execute a single bundled entry point (`main: dist/index.js`, with optional `pre:` and `post:` cleanup hooks) directly on the runner's Node runtime using `@actions/core` and `@actions/github`.

- **Pre/Post lifecycle**: Ideal for actions that acquire temporary resources (starting a background proxy, logging into a registry) in `pre:` or `main:` and must revoke credentials or stop processes in `post:` regardless of job failure.
- **Bundling requirement**: The runner executes `dist/index.js` directly without running `npm install`. All dependencies must be compiled into `dist/` (via `esbuild`, `rolldown`, or `@vercel/ncc`) and committed to the action repository.

### 3. Docker Container Actions (`using: docker`)

Container actions bind-mount `$GITHUB_WORKSPACE` into `/github/workspace` inside an OCI container and invoke the container's `ENTRYPOINT` with `args:` or `INPUT_*` environment variables.

- **Pre-built images over `Dockerfile`**: Pointing `runs.image` to a pre-built registry image (`docker://ghcr.io/org/lint-action:v1.2.0`) avoids rebuilding the image on every CI run.
- **Platform lock-in**: Docker actions fail immediately on `macos-*` and `windows-*` runners.

## Custom Actions vs Reusable Workflows (`workflow_call`)

Use a **custom action** when you want to encapsulate **steps** inside a caller's existing job (sharing the job's filesystem, installed tools, and runner). Use a **reusable workflow** (`on: workflow_call`) when you want to standardize **entire jobs or multi-job DAGs**—including `runs-on`, `permissions:`, `secrets: inherit`, `environment:` deployment approvals, and `strategy.matrix`.

## Distribution and Versioning Contract

Consumers pin external actions by commit SHA (`uses: org/my-action@<40-char-sha> # v1.4.0`), while release automation typically maintains:
- Immutable full semver tags (`v1.4.0`) for exact auditability.
- Floating major tags (`v1`) updated on backwards-compatible releases for consumers who track major versions.

> [!IMPORTANT]
> Never introduce a breaking change to `inputs`, `outputs`, or required `permissions` under an existing major tag (`v1`). Bump the major version (`v2`) so downstream callers pinning `@v1` do not break silently.

## Common Action Authoring Failure Modes

- **Omitting `shell:` in composite actions**: Fails workflow parsing at runtime with `Required property is missing: shell`.
- **Uncommitted `dist/` in JS actions**: Editing `src/index.ts` without regenerating and committing `dist/index.js` causes CI to run stale compiled code.
- **Reading `secrets` directly inside `action.yml`**: Custom actions have no direct access to the caller's `secrets` context; any required token must be passed explicitly via `inputs:`.
- **Docker actions on non-Linux runners**: Invoking a `using: docker` action inside a `macos-15` or `windows-2022` matrix leg fails with `Container action is only supported on Linux`.
