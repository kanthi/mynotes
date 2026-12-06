---
title: Theory
---

# Theory: A Sync is a Phased Transaction with Optional Jobs

A naive `kubectl apply -f manifests/` sends every YAML file in a directory to the Kubernetes API server in lexical order without waiting for anything to become ready. If a `Deployment` starts before its database migration `Job` completes, or a `Service` is created before a `Namespace` or `CustomResourceDefinition` exists, pods crash-loop until Kubernetes' backoff timers eventually recover—or fail permanently.

Argo CD turns `kubectl apply` into a **deterministic, health-gated, multi-phase state machine**. Every sync operation executes as an ordered sequence of **Phases** (`PreSync`, `Sync`, `PostSync`), subdivided internally into **Sync Waves** (integer priority buckets), where each wave must pass health checks before the next wave begins.

## Separation of Concerns: Phases vs. Waves

Argo CD separates *lifecycle hooks* (imperative one-shot tasks like database migrations, smoke tests, and cache warmups) from *declarative application resources* (Deployments, Services, ConfigMaps):

- **Sync Phases** (`PreSync`, `Sync`, `PostSync`, `SyncFail`, `PostDelete`) define *when* in the transaction lifecycle a **hook** runs relative to the core application manifests.
- **Sync Waves** (`argocd.argoproj.io/sync-wave`) define *ordering within* any phase. Waves are signed integers (default `"0"`), sorted from lowest to highest (`-5`, `-1`, `0`, `1`, `10`).

```text
┌─────────┐     ┌──────────────────────────────────┐     ┌──────────┐
│ PreSync │ ──► │               Sync               │ ──► │ PostSync │
│ (Hooks) │     │ Wave -2 ─► Wave 0 ─► Wave 1 ...  │     │ (Hooks)  │
└────┬────┘     └────────────────┬─────────────────┘     └────┬─────┘
     │                           │                            │
     └───────────────┬───────────┴────────────────────────────┘
                     ▼ (on any phase failure)
                 ┌──────────┐
                 │ SyncFail │
                 │ (Hooks)  │
                 └──────────┘
```

## Hooks Are Not Tracked as Application State

A resource annotated with `argocd.argoproj.io/hook` is **excluded from the normal `Synced` / `OutOfSync` diff calculation** and is **never pruned** by Argo CD's standard pruning pass.

This distinction is fundamental:

- **Regular resources** (no `hook` annotation) represent continuous desired state. Argo CD diffs them every 3 minutes, flags manual edits as `OutOfSync`, and deletes them if removed from Git (when `prune: true`).
- **Hook resources** (with `argocd.argoproj.io/hook`) represent transactional execution steps. They are created only during a sync operation, evaluated for health until they complete, and governed by `hook-delete-policy` rather than Git pruning.

> [!IMPORTANT]
> Because hooks are excluded from `OutOfSync` diffing, editing a `PreSync` Job's YAML in Git will not trigger an `OutOfSync` status by itself if no regular resources changed. A sync only runs when at least one non-hook resource is `OutOfSync` or when a user/pipeline explicitly triggers `argocd app sync`.

## The Synchronization Gate

Within every phase and every wave, Argo CD enforces a strict **apply-then-wait-for-health** barrier:

1. **Apply:** Argo CD applies all manifests belonging to the current `(phase, wave)` tuple.
2. **Wait:** The `application-controller` polls the health status of every resource in that wave.
3. **Gate:**
   - If all resources in the wave report `Healthy`, Argo CD advances to the next wave (or next phase).
   - If any resource reports `Degraded` (for example, a `Job` hits `backoffLimit` or a `Deployment` hits `ProgressDeadlineExceeded`), the sync transaction **aborts immediately** and transitions to `SyncFail` (if `SyncFail` hooks exist).
   - While resources report `Progressing`, the sync remains `Running` and waits.

> [!NOTE]
> By default, Argo CD spaces wave transitions by a short internal delay (`ARGOCD_SYNC_WAVE_DELAY`, defaulting to `2s`) after all resources in a wave report `Healthy`, giving Kubernetes controllers a brief window to settle status conditions before the next wave begins.

## Idempotency and Re-Entrancy

Because a sync transaction can be retried, aborted midway, or triggered manually multiple times, every hook and wave must be designed to be **idempotent**:

- **Database migrations** in `PreSync` must track applied versions (e.g., Flyway, Liquibase, Goose, Atlas, or Alembic) so re-running the migration Job on a retry is a safe no-op.
- **Job names** must not collide with completed Jobs from previous syncs; Kubernetes `Job` specs are largely immutable, so attempting to apply a new `spec.template` onto an existing `Job` name fails with an API server `Invalid` error unless `generateName` or `BeforeHookCreation` deletion is used.
- **Wave ordering** must account for partial failure: if Wave `-1` succeeds and Wave `0` fails, the next sync attempt will re-run `PreSync` and re-apply Wave `-1` before retrying Wave `0`.

## Additional Resources

- [Sync Phases](01-sync-phases.md)
- [Names and Sync Waves](02-generate-name-and-waves.md)
- [When a Hook Fails](03-hook-failures.md)
- [Application Health](../04-clusters-and-diff/04-application-health.md)
