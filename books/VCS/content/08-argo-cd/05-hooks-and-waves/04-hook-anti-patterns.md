---
title: Hook Anti-Patterns
---

# Hook Anti-Patterns

Sync hooks and waves solve real ordering problems, but overusing them or treating Argo CD as a general-purpose CI/CD pipeline runner introduces brittle failure modes, slow deployments, and hidden state. Below are the most common hook anti-patterns seen in production and their declarative alternatives.

## Anti-Pattern 1: Running `kubectl` or `helm` Inside a Hook

Embedding `kubectl apply`, `kubectl patch`, or `helm upgrade` inside a `PreSync` or `PostSync` `Job` bypasses GitOps entirely:

- Argo CD cannot diff, track, or prune resources created imperatively by a script inside a hook.
- The hook Pod requires elevated cluster-wide RBAC (`ServiceAccount` with `edit` or `cluster-admin`), widening the blast radius of any container compromise.
- Drift on those imperatively created objects goes undetected.

**Fix:** Declare all Kubernetes resources directly in Git and use **Sync Waves** (`argocd.argoproj.io/sync-wave`) to control creation order.

## Anti-Pattern 2: Using `PreSync` for Application Init Dependencies

Putting a `PreSync` Job in place to "wait for Redis/Postgres to be ready" or "create a ConfigMap from an API call" couples deployment timing to transient cluster state and stalls every sync if an external dependency hiccups.

**Fix:**
- Use Kubernetes **`initContainers`** in the `Deployment` for per-Pod startup readiness checks.
- Use **External Secrets Operator** or a dedicated Kubernetes operator for dynamic configuration/secrets, rather than imperative `PreSync` scripts.
- Use **Sync Waves** if the dependency is managed inside the same `Application`.

## Anti-Pattern 3: Long-Running or Unbounded Hooks

A hook `Job` without `activeDeadlineSeconds` or with a 30-minute data backfill script blocks the `Application`'s operation queue. While a sync operation is `Running`:

- No new Git commits can be synced until the operation finishes or is manually terminated.
- Automated `selfHeal` is blocked.
- In an `ApplicationSet` or multi-service release, a single stalled hook blocks downstream pipelines waiting on `argocd app wait`.

**Fix:**
- Always set `activeDeadlineSeconds` and `backoffLimit` on every hook `Job`.
- Keep `PreSync` hooks fast (seconds to a few minutes, such as backward-compatible schema migrations). Run multi-hour data backfills as asynchronous background workers or dedicated `CronJob`s / Argo Workflows outside the sync critical path.

## Anti-Pattern 4: Non-Idempotent `PreSync` Migrations

A `PreSync` Job that runs `CREATE TABLE users ...` (without `IF NOT EXISTS` or a migration version table) succeeds on the first sync and fails on every subsequent sync—or fails mid-migration and breaks retries.

**Fix:** Use a transactional, version-tracked migration tool (Flyway, Liquibase, Goose, Atlas, Alembic) and design schema changes using the **expand-and-contract** pattern so both the old and new application replicas can run concurrently during a rolling update.

## Anti-Pattern 5: Static `Job` Names Without `BeforeHookCreation`

Defining `metadata.name: smoke-test` with `hook-delete-policy: HookFailed` (or no delete policy) works on the first deployment and fails on the second deployment with `spec.template: field is immutable` as soon as the image tag changes.

**Fix:** Use `metadata.generateName: smoke-test-` paired with `ttlSecondsAfterFinished`, or use `hook-delete-policy: BeforeHookCreation`.

## Anti-Pattern 6: Replacing Notifications Controller with `PostSync` Hooks

Creating a `PostSync` `curl` Job in every `Application` repository to send Slack messages duplicates boilerplate across dozens of repos, consumes cluster Pod scheduling overhead on every sync, and fails if the cluster's egress proxy is down.

**Fix:** Use **Argo CD Notifications** (`argocd-notifications-controller`), which evaluates sync and health state transitions centrally without spawning Pods in workload namespaces. Reserve `PostSync`/`SyncFail` hooks for workload-specific actions (such as running an integration test suite against the newly deployed service).

## Anti-Pattern 7: Over-Granular Sync Waves

Assigning waves `-10`, `-9`, `-8`, ..., `10` to every `ConfigMap`, `Secret`, `ServiceAccount`, `Service`, and `Deployment` forces Argo CD to serialize `kubectl apply` across 20 sequential health-check barriers, turning a 15-second sync into a 3-minute sync.

**Fix:** Keep almost all resources in the default wave (`"0"`). Argo CD already applies `Namespace`, `ServiceAccount`, `ConfigMap`, `Secret`, `Service`, and `Deployment` in the right API order within Wave `0`. Only introduce a separate wave when Resource B genuinely requires Resource A to pass a **health check** (e.g., a database `StatefulSet` or a CRD operator) before Resource B's Pods can start.

## Quick Checklist Before Adding a Hook

1. Can this be a regular declarative resource in Git instead? If yes, do not use a hook.
2. Is the hook idempotent if retried three times in a row?
3. Does the `Job` set both `backoffLimit` and `activeDeadlineSeconds`?
4. Does it use `generateName` (with `ttlSecondsAfterFinished`) or `BeforeHookCreation`?
5. Are failed Pod logs preserved (`BeforeHookCreation` rather than `HookFailed`)?

## Additional Resources

- [Theory: A Sync is a Phased Transaction with Optional Jobs](00-theory.md)
- [Sync Phases](01-sync-phases.md)
- [When a Hook Fails](03-hook-failures.md)
- [Slack Notifications](../09-notifications-secrets-bluegreen/01-slack-notifications.md)
