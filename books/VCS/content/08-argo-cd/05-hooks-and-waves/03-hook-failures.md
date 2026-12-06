---
title: When a Hook Fails
---

# When a Hook Fails

When a hook fails during a sync operation, Argo CD treats the failure as a transaction abort. Understanding the exact failure mechanics—how `Job` retries interact with Argo CD's sync retries, how `SyncFail` hooks trigger, and how to recover stuck operations—prevents silent deployment deadlocks.

## How Argo CD Detects Hook Failure

Argo CD does not inspect container exit codes directly; it delegates failure detection to the resource's **Health Check**:

- **For a `Job`:** Kubernetes retries failed Pods up to `spec.backoffLimit` times (default `6`). While retries are in progress, the `Job` health remains `Progressing`, and Argo CD keeps waiting. Only when `backoffLimit` is exhausted—or `spec.activeDeadlineSeconds` is exceeded—does Kubernetes set the `Failed=True` condition on the `Job`. Argo CD's health check then reports `Degraded`, which immediately fails the sync phase.
- **For a `Pod`:** A `Pod` with `restartPolicy: Never` transitions to `Failed` (`Degraded` in Argo CD) on its first non-zero exit. A `Pod` with `restartPolicy: OnFailure` stays `Progressing` in `CrashLoopBackOff` indefinitely until deleted or timed out.

> [!CAUTION]
> Never leave `spec.activeDeadlineSeconds` unset on a hook `Job` with `restartPolicy: OnFailure`. If the container hangs or crashes repeatedly, the `Job` will remain `Progressing` forever, locking the `Application` in an infinite `Syncing` state and blocking all future automated or manual syncs.

## What Happens to Subsequent Phases and Waves

When a hook transitions to `Degraded`:

1. **Execution halts immediately:**
   - If a `PreSync` hook fails, the `Sync` phase **never starts**. Your live workloads remain untouched on the previous version.
   - If a `Sync` wave fails, higher waves do not run.
   - If a `PostSync` hook fails, the `Sync` phase has **already applied** the new manifests to the cluster; Argo CD does **not** automatically roll back `Sync` resources when `PostSync` fails.
2. **Operation status becomes `Failed` (or `Error`):** The `Application` remains `OutOfSync` (if `PreSync` failed) or `Synced` (if `PostSync` failed), and `status.operationState.phase` is recorded as `Failed`.
3. **`SyncFail` hooks execute:** Any resource annotated with `argocd.argoproj.io/hook: SyncFail` is created.
4. **Sync retry policy evaluates:** If `spec.syncPolicy.retry` is configured, Argo CD schedules a new sync attempt after the backoff window.

## Using `SyncFail` Hooks for Alerting and Cleanup

A `SyncFail` hook runs whenever *any* preceding phase (`PreSync`, `Sync`, or `PostSync`) fails. It is commonly used to post failure context to Slack, PagerDuty, or an internal deployment tracker:

```yaml
apiVersion: batch/v1
kind: Job
metadata:
  generateName: notify-sync-fail-
  annotations:
    argocd.argoproj.io/hook: SyncFail
    argocd.argoproj.io/hook-delete-policy: HookSucceeded
spec:
  backoffLimit: 2
  activeDeadlineSeconds: 60
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: notify
          image: curlimages/curl:8.10.1
          env:
            - name: WEBHOOK_URL
              valueFrom:
                secretKeyRef:
                  name: deploy-alerts
                  key: slack-webhook-url
          command:
            - sh
            - -c
            - |
              curl -fsS -X POST "$WEBHOOK_URL" \
                -H 'Content-Type: application/json' \
                -d '{"text":"Argo CD sync failed for payments-api. Check argocd app get payments-api."}'
```

> [!NOTE]
> `SyncFail` hooks are **not** executed if a user manually terminates an in-progress sync (`argocd app terminate-op`). They only trigger on natural phase or hook failures.

## Interaction with `syncPolicy.retry` and Auto-Sync

When automated sync (`automated: {}`) is enabled alongside `retry`:

```yaml
spec:
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
    retry:
      limit: 3
      backoff:
        duration: 10s
        factor: 2
        maxDuration: 3m
```

If a `PreSync` migration fails due to a transient database connection timeout:

- Attempt 1 fails -> `SyncFail` runs -> Argo CD waits `10s` -> Attempt 2 starts (re-running `PreSync`).
- Attempt 2 fails -> `SyncFail` runs -> Argo CD waits `20s` -> Attempt 3 starts.
- If Attempt 3 fails, Argo CD stops retrying that revision and leaves the `Application` in `Failed` until a new Git commit arrives or an operator intervenes manually.

> [!WARNING]
> If `HookFailed` is set on `hook-delete-policy`, Argo CD deletes the failed `Job` and its `Pod` immediately upon failure—destroying the container logs you need to diagnose why the hook failed. Use `BeforeHookCreation` (or `HookSucceeded` + `ttlSecondsAfterFinished`) so failed hook Pods remain inspectable.

## Debugging and Recovering a Failed Hook

When a sync fails on a hook, inspect the operation state and the hook Pod logs:

```bash
# 1. Check which phase/wave failed and read the error message
argocd app get payments-api --show-operation

# 2. List hook Jobs and Pods in the target namespace
kubectl get jobs,pods -n prod -l app.kubernetes.io/instance=payments-api

# 3. Read logs from the failed hook Pod
kubectl logs -n prod job/payments-db-migrate-7x9k2 --all-containers
```

If a hook is **stuck indefinitely** in `Running` / `Progressing` (for example, a Pod stuck in `ImagePullBackOff` with no `activeDeadlineSeconds`), terminate the operation before fixing and re-syncing:

```bash
# Terminate the stuck sync operation
argocd app terminate-op payments-api

# Delete the stuck hook Job manually if needed
kubectl delete job payments-db-migrate-7x9k2 -n prod
```

Once the root cause (such as a bad migration SQL statement, missing secret, or wrong image tag) is fixed in Git, Argo CD detects the new commit and starts a fresh sync transaction.

## Additional Resources

- [Sync Phases](01-sync-phases.md)
- [Names and Sync Waves](02-generate-name-and-waves.md)
- [Hook Anti-Patterns](04-hook-anti-patterns.md)
- [Retries and Sync Options](../03-applications-and-sync/04-retries-and-sync-options.md)
