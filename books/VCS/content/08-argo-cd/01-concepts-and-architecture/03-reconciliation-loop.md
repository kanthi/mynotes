---
title: The Argo CD Reconciliation Loop
---

# The Argo CD Reconciliation Loop

Argo CD implements Kubernetes' level-triggered control pattern across two external systems: Git/OCI repositories (desired state) and one or more Kubernetes API servers (actual state). Every `Application` resource is reconciled independently by a continuous loop that fetches, renders, diffs, assesses health, and optionally applies changes.

![Argo CD reconciliation loop connecting Git repositories, the Repo Server, the Application Controller, and target Kubernetes clusters](../../../images/diagram-vcs-argocd-reconciliation.svg)

## Triggers That Start a Reconciliation Cycle

A reconciliation pass for an `Application` is queued when any of four events occurs:

1. **Periodic Resync Timer**: By default, Argo CD polls every Git source every `180s` (`timeout.reconciliation` in `argocd-cm`). This guarantees eventual convergence even if webhooks are dropped.
2. **Git Webhook Notification**: A push event sent to `argocd-server` at `/api/webhook` invalidates the Redis manifest cache for the matching repository and revision, triggering an immediate refresh within seconds.
3. **Kubernetes Watch Event**: The Application Controller maintains long-lived Informers on managed clusters. When a tracked resource (such as a `Deployment`, `Service`, or `ConfigMap`) is modified or deleted out-of-band, the Informer event queues that `Application` for immediate diffing and, if `selfHeal: true`, remediation.
4. **Explicit Operator Refresh**: Running `argocd app get <app> --refresh` (or `--hard-refresh` to bypass the Redis manifest cache) forces an on-demand cycle.

## Step-by-Step Execution Pipeline

Inside each cycle, the Application Controller and Repo Server execute five deterministic stages:

### 1. Revision Resolution and Manifest Rendering

The Application Controller asks the Repo Server over gRPC (`GenerateManifest`) to render `spec.source` (or `spec.sources`) at `spec.source.targetRevision`. The Repo Server resolves branches like `main` to an exact Git commit SHA, checks Redis for a cached manifest bundle keyed by `(repoURL, commitSHA, path, helmValuesHash)`, and on a cache miss runs `helm template`, `kustomize build`, Jsonnet, or a Config Management Plugin (CMP).

### 2. Live State Lookup from Informer Caches

Rather than issuing expensive `kubectl get` calls against target clusters on every tick, the Application Controller reads the current live objects from its in-memory Kubernetes Informer cache, filtered by the `argocd.argoproj.io/instance` tracking label (or annotation, depending on `application.resourceTrackingMethod`).

### 3. Normalization and Diff Calculation

The diff engine normalizes both desired and live objects—stripping server-generated fields (`metadata.uid`, `metadata.resourceVersion`, `status`), applying `spec.ignoreDifferences` rules, and running a three-way or Server-Side Apply dry-run diff. If any field differs, `status.sync.status` transitions to `OutOfSync`.

### 4. Health Assessment

Independently of sync status, Argo CD evaluates `status.health.status` (`Healthy`, `Progressing`, `Degraded`, `Suspended`, `Missing`) using built-in Go health checks for standard Kubernetes kinds and Lua scripts (in `argocd-cm`) for custom resources.

### 5. Sync Execution

If `spec.syncPolicy.automated` is enabled (and not blocked by an active `AppProject` sync window) or a human triggers a sync, the controller executes `PreSync` hooks, applies manifests in ascending `sync-wave` order, and runs `PostSync` hooks.

## Inspecting Loop Behavior in Practice

You can observe cache hits, refresh timestamps, and controller queue latency directly with `argocd` and `kubectl`:

```bash
# Force a hard refresh bypassing the Redis manifest cache
argocd app get orders-api --hard-refresh

# Preview the exact three-way or SSA diff before syncing
argocd app diff orders-api

# Check Argo CD controller reconciliation queue depth and latency metrics
kubectl -n argocd port-forward svc/argocd-metrics 8082:8082 &
curl -s http://localhost:8082/metrics | grep -E "argocd_app_reconcile_(count|duration)"
```

> [!TIP]
> In `argocd-cm`, set `resource.trackingMethod: annotation` (or `annotation+label`) if your workloads share namespaces with Helm or third-party operators that overwrite standard `app.kubernetes.io/instance` labels.

## Failure Modes in the Reconciliation Loop

- **Manifest Cache Staleness**: When using mutable Helm chart versions or floating `file://` values without bumping the Git commit SHA, the Repo Server serves stale manifests from Redis. Use `--hard-refresh` to diagnose and pin immutable versions in production.
- **Git Rate Limiting (`429 Too Many Requests`)**: Polling hundreds of `Application` resources pointing to the same GitHub or GitLab organization every `180s` can exhaust API/Git rate limits. Configure Git webhooks and increase `timeout.reconciliation` (for example, `600s` or `900s`) as a safety net.
- **Controller Informer RBAC Gaps**: If the cluster role granted to Argo CD lacks `list`/`watch` permissions for a CRD present in Git, the Informer fails to start and the `Application` remains stuck in `Unknown` or `ComparisonError`.
- **Repo Server OOMKills**: Rendering large umbrella Helm charts (such as `kube-prometheus-stack`) concurrently spikes Repo Server memory. Set `ARGOCD_EXEC_TIMEOUT` and scale `argocd-repo-server` replicas and memory limits accordingly.
