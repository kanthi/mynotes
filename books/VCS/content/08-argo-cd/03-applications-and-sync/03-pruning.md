---
title: Pruning
---

# Pruning

Pruning is the deletion of live Kubernetes resources that are no longer present in the Git source of an Argo CD `Application`. Without pruning, removing a `ConfigMap`, `Deployment`, or `Ingress` from Git leaves orphaned objects running in the cluster indefinitely. With unguarded pruning, a misplaced file or refactored directory can delete stateful workloads or namespaces.

## How Argo CD Tracks Resource Ownership

Argo CD only prunes resources it knows belong to the `Application`. Tracking behavior is configured cluster-wide in `argocd-cm` via `application.resourceTrackingMethod`:

- **`annotation` (recommended, default in modern Argo CD):** Adds `argocd.argoproj.io/tracking-id` containing `<app-name>:<group>/<kind>:<namespace>/<name>`. This avoids collisions with `app.kubernetes.io/instance` labels used by Helm charts or other tools.
- **`label` (legacy):** Uses `app.kubernetes.io/instance`. Helm charts frequently set `app.kubernetes.io/instance` to the Helm release name, which can cause Argo CD to misattribute or fail to prune resources.
- **`annotation+label`:** Writes both, using the annotation as authoritative.

Verify the active tracking method in your installation:

```bash
kubectl -n argocd get configmap argocd-cm -o jsonpath='{.data.application\.resourceTrackingMethod}'
```

Inspect the tracking annotation on a managed resource:

```bash
kubectl -n payments get deployment payments-api \
  -o jsonpath='{.metadata.annotations.argocd\.argoproj\.io/tracking-id}'
```

## Enabling Pruning: Manual vs. Automated

When `spec.syncPolicy.automated.prune` is `false` (or automated sync is disabled), deleted Git manifests appear in the UI and CLI with status `OutOfSync` and prune state `RequiresPruning`.

To prune manually during a one-off sync:

```bash
argocd app sync payments-api --prune
```

To enable automatic pruning whenever a manifest is removed from Git:

```yaml
spec:
  syncPolicy:
    automated:
      prune: true
```

## Protecting Critical Resources from Pruning

Certain resources—such as `PersistentVolumeClaim`, `Namespace`, `Secret`s holding TLS keys, or `CustomResourceDefinition`s—should survive even if an `Application` is refactored or a manifest is temporarily removed.

### Resource-Level Protection

Annotate the manifest in Git with `Prune=false`:

```yaml
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: postgres-data
  annotations:
    argocd.argoproj.io/sync-options: Prune=false
spec:
  accessModes:
    - ReadWriteOnce
  resources:
    requests:
      storage: 50Gi
```

When `postgres-data` is removed from Git, Argo CD skips deleting it during sync and logs that pruning was skipped due to `Prune=false`.

> [!CAUTION]
> `argocd.argoproj.io/sync-options: Prune=false` protects a resource during `sync` operations, **not** if an operator deletes the entire `Application` with cascading deletion (`kubectl delete application ...` or `argocd app delete --cascade`). To protect against `Application` deletion, remove the `resources-finalizer.argocd.argoproj.io` finalizer from the `Application` metadata or use `argocd app delete --cascade=false`.

### Ordering Deletions with `PruneLast`

By default, Argo CD prunes removed resources at the start of the sync phase. If you replace an `Ingress` or `ValidatingWebhookConfiguration` with a renamed version, pruning first creates a brief outage before the new object is created.

Set `PruneLast=true` in `syncOptions` (or on an individual resource) so Argo CD creates and updates all current manifests first, and only deletes removed resources at the end of the sync:

```yaml
spec:
  syncPolicy:
    syncOptions:
      - PruneLast=true
```

### Controlling Deletion Propagation

Kubernetes garbage collection supports three propagation policies, configurable via `PrunePropagationPolicy` in `syncOptions`:

- `foreground` (default in Argo CD): Deletes dependent objects (Pods, ReplicaSets) before removing the parent object (`Deployment`), blocking until dependents are gone.
- `background`: Deletes the parent immediately and lets the Kubernetes garbage collector clean up dependents asynchronously.
- `orphan`: Deletes the parent object while leaving its dependents running in the cluster.

```yaml
spec:
  syncPolicy:
    syncOptions:
      - PrunePropagationPolicy=background
```

## Safe Application Refactoring Without Accidental Prune

Moving a resource from `app-a` to `app-b` while `app-a` has `automated.prune: true` causes a race: if `app-a` syncs the removal before `app-b` adopts the resource, the live object is deleted.

Follow this sequence to transfer ownership safely:

1. Temporarily set `prune: false` on `app-a` (or add `argocd.argoproj.io/sync-options: Prune=false` to the resource).
2. Remove the resource from `app-a`'s Git path and add it to `app-b`'s Git path.
3. Sync `app-b` so it updates the `argocd.argoproj.io/tracking-id` annotation to `app-b`.
4. Re-enable `prune: true` on `app-a`.

## Common Failure Modes

- **Foreground pruning deadlock on stuck finalizers:** If a `Namespace` or `PVC` being pruned has a stuck finalizer (for example, a CSI driver failing to detach a volume), `PrunePropagationPolicy=foreground` holds the `Application` sync in `Running` until `Operation` times out. Switching to `background` or clearing the underlying CSI/controller issue unblocks the sync.
- **Orphaned resources after `Prune=false`:** Leaving `Prune=false` on temporary resources accumulates unused `ConfigMap`s and `Job`s over time. Periodically audit resources with `argocd app resources <app> --orphaned`.
- **Cascading delete wiping a cluster:** Running `kubectl delete -f app.yaml` on an `Application` that carries `metadata.finalizers: [resources-finalizer.argocd.argoproj.io]` deletes every managed resource in the target cluster, ignoring `Prune=false`.
