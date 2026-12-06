---
title: Retries and Sync Options
---

# Retries and Sync Options

Kubernetes deployments frequently hit transient failures: a Custom Resource Definition (CRD) is not yet established when its Custom Resource is applied, an admission webhook pod is restarting, or the API server returns `429 Too Many Requests`. Argo CD provides `spec.syncPolicy.retry` for bounded exponential backoff and `spec.syncPolicy.syncOptions` for tuning how manifests are validated and applied.

## Configuring Retries with Exponential Backoff

When a sync fails, Argo CD marks `status.operationState.phase` as `Failed` or `Error`. Without a retry policy, an automated sync stops until a new Git commit arrives or an operator intervenes. Adding `spec.syncPolicy.retry` instructs the controller to re-attempt failed syncs with exponential backoff:

```yaml
spec:
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
    retry:
      limit: 5
      backoff:
        duration: 5s
        factor: 2
        maxDuration: 3m
      refresh: true
```

How each field behaves:

- **`limit`**: Maximum number of retry attempts. Setting `-1` retries indefinitely (avoid `-1` in production, as permanent schema errors will hammer the API server and Git repo-server).
- **`backoff.duration`**: Initial wait before the first retry (`5s` here).
- **`backoff.factor`**: Multiplier applied after each failure (`5s` → `10s` → `20s` → `40s` → `80s`).
- **`backoff.maxDuration`**: Ceiling on the wait interval (`3m`).
- **`refresh: true`**: Forces Argo CD to re-fetch Git manifests and re-run comparison before each retry, rather than re-applying a stale cached manifest bundle.

Inspect retry progress on a failing application:

```bash
argocd app get payments-api --show-operation
```

## Production `syncOptions` Reference

`spec.syncPolicy.syncOptions` accepts a list of `Key=Value` strings that alter apply, validation, and pruning behavior across the entire `Application`. Most options can also be applied to a single manifest using the `argocd.argoproj.io/sync-options` annotation.

| Sync Option | Scope | Effect |
| :--- | :--- | :--- |
| `ServerSideApply=true` | App / Resource | Uses Kubernetes Server-Side Apply (`fieldManager: argocd-controller`) instead of client-side 3-way merge. |
| `ApplyOutOfSyncOnly=true` | App | Applies only resources currently marked `OutOfSync`, reducing API server load on large apps. |
| `CreateNamespace=true` | App | Creates `spec.destination.namespace` if it does not exist. |
| `RespectIgnoreDifferences=true` | App | Ignores fields configured in `spec.ignoreDifferences` during the apply phase as well as the diff phase. |
| `SkipDryRunOnMissingResource=true` | App / Resource | Skips `kubectl apply --dry-run` when a CRD is not yet installed in the cluster. |
| `Validate=false` | App / Resource | Passes `--validate=false` to `kubectl` (bypasses OpenAPI schema validation). |
| `PruneLast=true` | App / Resource | Defers pruning removed resources until after all current resources are synced. |
| `PrunePropagationPolicy=background` | App | Sets deletion propagation (`foreground`, `background`, or `orphan`). |
| `Replace=true` | App / Resource | Uses `kubectl replace` instead of `kubectl apply`. |
| `Force=true` | App / Resource | Deletes and recreates resources on immutable-field conflicts. |
| `FailOnSharedResource=true` | App | Fails the sync if any resource is already tracked by another Argo CD `Application`. |

### `ServerSideApply=true`

Traditional client-side apply stores the entire previous manifest in the `kubectl.kubernetes.io/last-applied-configuration` annotation, which fails once a resource (such as a large CRD like `prometheus-operator` or `istio`) exceeds Kubernetes' 262,144-byte annotation limit. `ServerSideApply=true` delegates field ownership tracking to the API server via `metadata.managedFields`, removes the 262 KB ceiling, and resolves multi-controller conflicts cleanly.

```yaml
spec:
  syncPolicy:
    syncOptions:
      - ServerSideApply=true
      - ApplyOutOfSyncOnly=true
      - CreateNamespace=true
```

> [!IMPORTANT]
> When migrating an existing `Application` to `ServerSideApply=true`, also add `ClientSideApplyMigration=true` (enabled by default in recent Argo CD versions) or verify `managedFields` ownership so Argo CD cleanly adopts fields previously owned by `kubectl-client-side-apply`.

### `SkipDryRunOnMissingResource=true` for CRD + CR Bundles

When a Helm chart or Kustomize base ships both a `CustomResourceDefinition` and a Custom Resource (for example, `cert-manager` and a `ClusterIssuer`) in the same `Application`, Argo CD runs a dry-run validation pass before applying. Because the CRD does not exist yet during dry-run, the sync fails before the CRD is ever created.

Add `SkipDryRunOnMissingResource=true` on the Custom Resource (or the `Application`):

```yaml
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata:
  name: letsencrypt-prod
  annotations:
    argocd.argoproj.io/sync-options: SkipDryRunOnMissingResource=true
```

Pair this with `retry` or sync waves so the Custom Resource applies cleanly once the CRD is established.

## Common Failure Modes

- **Using `Force=true` or `Replace=true` at the Application level:** `Force=true` issues delete-and-recreate on immutable-field errors (for example, changing `spec.volumeClaimTemplates` on a `StatefulSet` or `spec.selector` on a `Deployment`). Applying `Force=true` globally can cause unexpected downtime; restrict it to specific resources (like immutable `Job`s) via per-resource annotations.
- **Omitting `ApplyOutOfSyncOnly=true` on large applications:** In applications with hundreds of manifests, re-applying every unchanged `ConfigMap` and `Secret` on every sync saturates the Kubernetes API server and triggers unnecessary controller watches.
- **Setting `Validate=false` globally:** Disabling OpenAPI validation hides typos in field names (such as `replcias: 3`), causing silent misconfigurations that Kubernetes would otherwise reject immediately.
