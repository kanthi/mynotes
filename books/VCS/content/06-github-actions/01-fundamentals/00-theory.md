---
title: Theory
---

# Theory: A Workflow is a Graph of Jobs Triggered by Git Events

A GitHub Actions workflow is an event-driven Directed Acyclic Graph (DAG) of isolated compute jobs. Unlike legacy CI servers that execute a linear script on a persistent shared build agent, GitHub Actions provisions an ephemeral runner for every job in the graph, injects a scoped identity token (`GITHUB_TOKEN`), and tears down the environment when the job exits.

## The Three-Tier Execution Hierarchy

Every automation pipeline in GitHub Actions decomposes into three strict layers:

1. **Workflow (`.github/workflows/*.yml`)**: Binds a set of Git or platform triggers (`on:`) to a DAG of jobs, global concurrency rules, and default permissions.
2. **Job (`jobs.<id>`)**: The unit of scheduling, isolation, and billing. Each job executes on its own runner VM or container, owns an independent filesystem, and declares dependencies on upstream jobs via `needs:`.
3. **Step (`steps[]`)**: A sequential shell command (`run:`) or packaged action (`uses:`) executing inside a single job's workspace. Steps within the same job share `$GITHUB_WORKSPACE`, environment variables written to `$GITHUB_ENV`, and running background processes/containers.

```text
Git / Platform Event (push, pull_request, merge_group, schedule)
  └─► Workflow Evaluation (on: filters, concurrency:, permissions:)
        ├─► Job A (Runner 1: lint) ──────┐
        │     └─► Step 1 -> Step 2       │ (needs: [A, B])
        ├─► Job B (Runner 2: unit-test) ─┴─► Job C (Runner 3: build-and-push)
        │     └─► Step 1 -> Step 2             └─► Step 1 -> Step 2
```

## State Isolation and Data Flow Across Jobs

Because Job A and Job B run on separate virtual machines—potentially on different architectures or operating systems—they share **zero** filesystem state or memory. Data crosses job boundaries only through explicit mechanisms:

| Mechanism | Scope | Max Payload / Retention | Typical Use Case |
| :--- | :--- | :--- | :--- |
| **Job `outputs`** | Downstream `needs.<id>.outputs` | Small strings (KB-scale) | Image tags, version numbers, boolean flags |
| **Workflow Artifacts** | Same workflow run (`upload-artifact` v4) | GB-scale; 1–90 days | Compiled binaries, test reports, SBOMs |
| **Actions Cache** | Repository / branch (`actions/cache` v4) | 10 GB total per repo (LRU) | Package manager stores (`~/.npm`, Go module cache) |
| **External Registries** | Cross-workflow / production | Registry limits | OCI images in GHCR, packages, Terraform state |

> [!IMPORTANT]
> Never use `actions/cache` to pass build artifacts from a `build` job to a `deploy` job. Caches are best-effort and subject to LRU eviction at any moment; use `actions/upload-artifact` and `actions/download-artifact` for deterministic intra-run handoffs.

## DAG Scheduling, Status Functions, and Concurrency

By default, all jobs without a `needs:` array start in parallel. Adding `needs: [lint, test]` turns the job into a fan-in node that waits until every listed upstream job succeeds.

GitHub Actions evaluates job conditions using four status check functions:

- `success()` *(implicit default)*: Runs only if all directly referenced `needs` jobs succeeded.
- `failure()`: Runs if any `needs` job failed (used for Slack/PagerDuty alerts or diagnostic uploads).
- `cancelled()`: Runs only if the workflow run was cancelled.
- `always()`: Runs regardless of upstream failure or cancellation.

> [!CAUTION]
> Using `if: always()` on a cleanup or notification job means it will still execute even when a user or `cancel-in-progress` cancels the run. Prefer `if: ${{ !cancelled() }}` when you want a job to run after both success and failure, but still abort cleanly on cancellation.

### Preventing Race Conditions with `concurrency`

Rapid pushes to a pull request or deployment branch can trigger overlapping workflow runs that finish out of order. A `concurrency:` block serializes or cancels runs sharing the same group key:

```yaml
concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true
```

For production deployment workflows, set `cancel-in-progress: false` so an in-flight `terraform apply` or database migration is never killed mid-transaction; instead, the newer run queues behind it.

## Event Triggers and Trust Boundaries

Every workflow run receives an automatically minted `GITHUB_TOKEN` whose permissions are governed by the `permissions:` block. The security boundary depends critically on **which event** triggered the workflow:

| Trigger Event | Code Checked Out | `GITHUB_TOKEN` on Fork PRs | Secrets Available on Fork PRs |
| :--- | :--- | :--- | :--- |
| `pull_request` | Merge commit of PR into base | Read-only | None (except `GITHUB_TOKEN`) |
| `pull_request_target` | Base branch (`main`) | Read/Write (if configured) | Yes (repository secrets) |
| `push` | Pushed commit SHA | N/A (same-repo) | Yes |
| `merge_group` | Merge queue temporary commit | N/A (same-repo) | Yes |

> [!WARNING]
> Checking out untrusted fork code (`actions/checkout` with `ref: ${{ github.event.pull_request.head.sha }}`) inside a `pull_request_target` workflow grants arbitrary PR code access to repository secrets and a write-scoped `GITHUB_TOKEN`. Reserve `pull_request_target` for label/metadata automation that never executes untrusted PR code.

## Common Architectural Failure Modes

- **Implicit ordering assumptions**: Two jobs without `needs:` run concurrently; a `deploy` job without `needs: [test, build]` will deploy untested code.
- **Branch protection deadlocks with `paths:`**: When a required status check workflow is skipped due to `paths:` or `paths-ignore:` filters, GitHub leaves the check in `Expected — Waiting for status to be reported`, blocking the PR indefinitely.
- **Unbounded job timeouts**: The default job timeout is 360 minutes (6 hours). A hung test or interactive prompt consumes runner minutes for 6 hours unless `timeout-minutes` is set explicitly.
