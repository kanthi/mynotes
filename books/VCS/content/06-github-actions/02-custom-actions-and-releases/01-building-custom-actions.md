---
title: Building Custom Actions
---

# Building Custom Actions

When workflow logic repeats across repositories or outgrows inline shell scripts, packaging it as a custom GitHub Action gives you versioned, testable, and reusable automation. GitHub Actions supports three action runtimes—**Composite**, **JavaScript/TypeScript (Node.js)**, and **Docker container**—each with distinct startup costs, portability guarantees, and failure modes.

## Choosing an Action Runtime

| Runtime | Supported Runners | Startup Overhead | Best Fit | Key Constraint |
| :--- | :--- | :--- | :--- | :--- |
| Composite | Linux, macOS, Windows | Lowest (inline steps) | Wrapping CLI tools, multi-step setup, calling existing actions | Every `run:` step must declare `shell:`; no `post:` cleanup hook |
| JavaScript (`node20` / `node24`) | Linux, macOS, Windows | Low (host Node binary) | API calls, complex branching, cross-platform logic, `pre`/`post` hooks | Dependencies must be bundled (e.g., `dist/index.js`) |
| Docker container | Linux only | Highest (pull or build image) | Heavy native toolchains, pinned OS libraries, isolated binaries | Cannot run on macOS or Windows; workspace UID/GID mapping traps |

> [!TIP]
> Start with a **composite action** when orchestrating existing CLI tools or marketplace actions. Move to **TypeScript/Node.js** when you need structured error handling, GitHub REST/GraphQL API logic, or `pre`/`post` lifecycle hooks. Reserve **Docker actions** for toolchains that are painful to install cross-platform.

## The `action.yml` Metadata Contract

Every custom action is defined by an `action.yml` (or `action.yaml`) file at the root of the action directory. It declares the public interface—`inputs`, `outputs`—and the `runs` block that tells the runner how to execute it.

```yaml
name: 'Verify Checksum'
description: 'Verifies a release artifact against its SHA-256 manifest'
author: 'Platform Engineering'

inputs:
  artifact-path:
    description: 'Path to the downloaded binary or archive'
    required: true
  checksum-file:
    description: 'Path to the SHA-256 checksums file'
    required: false
    default: 'checksums.txt'

outputs:
  verified-digest:
    description: 'The verified SHA-256 hex digest'
    value: ${{ steps.verify.outputs.digest }}

runs:
  using: 'composite'
  steps:
    - name: Verify SHA-256 digest
      id: verify
      shell: bash
      env:
        ARTIFACT_PATH: ${{ inputs.artifact-path }}
        CHECKSUM_FILE: ${{ inputs.checksum-file }}
      run: |
        set -euo pipefail
        "${GITHUB_ACTION_PATH}/scripts/verify.sh" "$ARTIFACT_PATH" "$CHECKSUM_FILE"
```

Two details in this contract prevent common bugs:

1. **Always pass `inputs.*` through `env:`** rather than interpolating `${{ inputs.artifact-path }}` directly inside `run:`. Direct interpolation injects user-controlled strings into the shell script before bash parses it.
2. **Use `$GITHUB_ACTION_PATH`** when invoking helper scripts stored inside the action repository. Relative paths like `./scripts/verify.sh` resolve against `$GITHUB_WORKSPACE` (the caller's repo), not the action's own directory.

## Composite Actions

Composite actions bundle multiple `run:` and `uses:` steps into a single `uses:` call. Unlike standard workflow jobs, a composite action runs inside the caller's job step context and shares the runner's filesystem, environment variables, and working directory.

### Required `shell:` and Output Plumbing

In a normal workflow job, `defaults.run.shell` can be omitted because the runner picks a platform default. In a composite action, **every `run:` step must specify `shell:` explicitly**, or workflow validation fails before the job starts.

To expose outputs from a composite action, write `key=value` to `$GITHUB_OUTPUT` in a step with an `id`, then map `outputs.<name>.value` in `action.yml`:

```bash
#!/usr/bin/env bash
# scripts/verify.sh
set -euo pipefail

artifact="${1:?missing artifact path}"
checksums="${2:?missing checksums file}"

expected=$(grep "  $(basename "$artifact")\$" "$checksums" | awk '{print $1}')
if [[ -z "$expected" ]]; then
  echo "::error file=${checksums}::No checksum entry found for ${artifact}"
  exit 1
fi

actual=$(sha256sum "$artifact" | awk '{print $1}')
if [[ "$expected" != "$actual" ]]; then
  echo "::error::Checksum mismatch for ${artifact}: expected ${expected}, got ${actual}"
  exit 1
fi

echo "digest=${actual}" >> "$GITHUB_OUTPUT"
```

> [!WARNING]
> Composite actions do not support `if:` conditions on individual steps in older runner versions unless running on modern GitHub-hosted or up-to-date self-hosted runners (v2.299.1+), and they **never** support `secrets:` directly—callers must pass secrets explicitly as `inputs`.

## JavaScript / TypeScript Actions

Node.js actions run directly on the runner's Node runtime (`using: 'node20'` or `using: 'node24'`) without spawning a container. They are fast, cross-platform, and support `pre` and `post` entry points for setup and cleanup (for example, starting a local proxy in `pre` and flushing logs in `post` even if the job fails).

### Project Structure and Bundling

The runner executes the single file pointed to by `runs.main` without running `npm ci`. You must bundle your TypeScript source and all `node_modules` dependencies into `dist/index.js` using a bundler such as `esbuild` or `@vercel/ncc`, and commit `dist/` to the repository.

```yaml
# action.yml
name: 'Label Size'
description: 'Applies a size label based on changed line count'
inputs:
  repo-token:
    description: 'GITHUB_TOKEN with pull-requests: write'
    required: true
runs:
  using: 'node20'
  main: 'dist/index.js'
  post: 'dist/cleanup.js'
  post-if: 'always()'
```

A minimal TypeScript implementation using `@actions/core` and `@actions/github`:

```typescript
// src/index.ts
import * as core from '@actions/core';
import * as github from '@actions/github';

async function run(): Promise<void> {
  try {
    const token = core.getInput('repo-token', { required: true });
    const octokit = github.getOctokit(token);
    const pr = github.context.payload.pull_request;

    if (!pr) {
      core.info('Not a pull_request event; skipping.');
      return;
    }

    const { owner, repo } = github.context.repo;
    const files = await octokit.paginate(octokit.rest.pulls.listFiles, {
      owner,
      repo,
      pull_number: pr.number,
      per_page: 100,
    });

    const totalChanges = files.reduce((sum, f) => sum + f.changes, 0);
    const label = totalChanges > 500 ? 'size/L' : totalChanges > 100 ? 'size/M' : 'size/S';

    await octokit.rest.issues.addLabels({
      owner,
      repo,
      issue_number: pr.number,
      labels: [label],
    });

    core.setOutput('label', label);
  } catch (error) {
    core.setFailed(error instanceof Error ? error.message : String(error));
  }
}

run();
```

Build the bundle with `esbuild` in `package.json`:

```json
{
  "name": "label-size-action",
  "version": "1.0.0",
  "scripts": {
    "build": "esbuild src/index.ts --bundle --platform=node --target=node20 --outfile=dist/index.js",
    "test": "vitest run"
  },
  "dependencies": {
    "@actions/core": "^1.11.1",
    "@actions/github": "^6.0.0"
  },
  "devDependencies": {
    "esbuild": "^0.24.0",
    "typescript": "^5.7.0",
    "vitest": "^2.1.0"
  }
}
```

> [!IMPORTANT]
> Add a CI check that runs `npm run build` and asserts `git diff --exit-code dist/`. A common failure mode in Node.js actions is merging a fix to `src/` while forgetting to rebuild `dist/`, leaving the published action running stale code.

## Docker Container Actions

Docker container actions package an exact Linux userspace—compilers, linters, C libraries—into an image. You can point `runs.image` to a local `Dockerfile` (built on every job run) or to a prebuilt registry image (`docker://ghcr.io/org/tool:v1.4.0`).

```yaml
# action.yml
name: 'Schema Lint'
description: 'Runs pinned OpenAPI linter in an isolated container'
inputs:
  spec-path:
    description: 'Path to OpenAPI specification'
    required: true
runs:
  using: 'docker'
  image: 'docker://ghcr.io/example/openapi-lint@sha256:4b825dc642cb6eb9a060e54bf8d69288fbee4904'
  args:
    - ${{ inputs.spec-path }}
```

If you build from a local `Dockerfile`:

```dockerfile
FROM alpine:3.21@sha256:a8560b36e8b8210634f77d9f7f9efd7ffa463e380b75e2e74aff4511df3ef88c
RUN apk add --no-cache bash jq curl
COPY entrypoint.sh /entrypoint.sh
ENTRYPOINT ["/entrypoint.sh"]
```

### Container Pitfalls

- **Linux-only**: Jobs using `macos-latest` or `windows-latest` fail immediately if they invoke a Docker action.
- **Root file ownership**: The GitHub Actions runner mounts `$GITHUB_WORKSPACE` into the container and sets the container's `HOME` to `/github/home`. If your container runs as `root` and writes build artifacts into `$GITHUB_WORKSPACE`, subsequent non-container steps running as the `runner` user may hit `EACCES` permission errors when deleting or modifying those files.
- **Slow cold starts**: Building a `Dockerfile` from scratch on every workflow run adds 30–120 seconds of build time. Publish prebuilt multi-stage images pinned by `@sha256:` digest instead.

## Local vs. External Distribution and Versioning

Actions can live inside the same repository as the workflows that use them or in a dedicated repository:

- **Local repository actions** (`.github/actions/verify-checksum/action.yml`): Invoked as `uses: ./.github/actions/verify-checksum` after `actions/checkout`. Ideal for repo-specific build glue because the action and the code it builds are versioned together in lockstep.
- **Dedicated action repositories**: Invoked as `uses: org/verify-checksum@<40-char-sha> # v1.2.0`.

When publishing a dedicated action, maintain immutable tags (`v1.2.0`) alongside an optional floating major tag (`v1`) only if internal policy permits, while requiring callers to pin to the full commit SHA. Never leave `dist/` out of release tags, and always test the compiled action in a real workflow matrix before tagging.

## Common Failure Modes

| Symptom | Root Cause | Fix |
| :--- | :--- | :--- |
| `Error: Input required and not supplied` or missing shell error | Composite `run:` step omitted `shell: bash` | Add `shell:` to every `run:` step in `action.yml` |
| `scripts/helper.sh: No such file or directory` | Script invoked with `./scripts/helper.sh` instead of `$GITHUB_ACTION_PATH` | Prefix internal paths with `"${GITHUB_ACTION_PATH}/"` |
| `Cannot find module '@actions/core'` | `dist/index.js` was not bundled or not committed | Bundle with `esbuild`/`ncc` and commit `dist/`; enforce with CI diff check |
| `Resource not accessible by integration` in Node action | Caller job `permissions:` lacks required scope | Document required `permissions:` in README and fail with a clear message |
| `Permission denied` in later steps after Docker action | Container wrote files as `root` into `$GITHUB_WORKSPACE` | Write outputs to `$GITHUB_OUTPUT` or fix ownership before exiting |
