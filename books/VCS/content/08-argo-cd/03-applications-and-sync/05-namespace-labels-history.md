---
title: Namespace, Labels, History
---

# Namespace, Labels, History

Beyond sync automation, an Argo CD `Application` controls how target namespaces are provisioned and labeled, how metadata is attached to the `Application` itself, and how deployment revisions are recorded for auditing and rollback.

## Target Namespace Provisioning and `managedNamespaceMetadata`

Every namespaced resource in `spec.source` is deployed into `spec.destination.namespace` unless the manifest explicitly declares a different `metadata.namespace`.

If the target namespace does not exist yet, `CreateNamespace=true` in `syncOptions` instructs Argo CD to create it automatically. However, `CreateNamespace=true` alone creates a bare namespace. In production clusters enforcing Kubernetes Pod Security Admission (PSA) or network-policy labels, you must also configure `spec.syncPolicy.managedNamespaceMetadata`:

```yaml
spec:
  destination:
    server: https://kubernetes.default.svc
    namespace: payments
  syncPolicy:
    syncOptions:
      - CreateNamespace=true
    managedNamespaceMetadata:
      labels:
        pod-security.kubernetes.io/enforce: restricted
        pod-security.kubernetes.io/warn: restricted
        team: checkout
      annotations:
        scheduler.alpha.kubernetes.io/node-selector: workload=general
```

> [!WARNING]
> `managedNamespaceMetadata` only takes effect when `CreateNamespace=true` is enabled. If the namespace already exists and was not created by Argo CD, Argo CD will **not** overwrite its labels or annotations unless you adopt the namespace or include a `Namespace` manifest directly in Git.

Verify the resulting namespace labels:

```bash
kubectl get namespace payments --show-labels
```

## Labels and Annotations on `Application` vs. Managed Resources

Labels on the `Application` custom resource (`metadata.labels` in namespace `argocd`) serve two purposes:

1. **Filtering and RBAC:** `argocd app list -l env=prod,team=checkout` and `AppProject` / RBAC policies can match applications by label.
2. **ApplicationSet propagation:** Generators pass metadata labels into generated `Application` manifests.

Labels on the `Application` object do **not** automatically propagate to the Pods or Deployments it manages. To stamp labels onto managed workloads, set them in your Kustomize `commonLabels`, Helm values, or individual manifests.

```bash
# List applications matching a label selector
argocd app list -l env=prod

# Add or update a label on an existing Application
kubectl -n argocd label application payments-api tier=backend --overwrite
```

### Tracking Annotations vs. `app.kubernetes.io/instance`

By default in modern Argo CD (`annotation` tracking), Argo CD attaches `argocd.argoproj.io/tracking-id` to every managed resource and leaves `app.kubernetes.io/instance` untouched for Helm or Kustomize to manage. Avoid overloading `app.kubernetes.io/instance` for Argo CD tracking unless backward compatibility with legacy tooling requires it.

## Revision History and Rollbacks

Each successful sync appends an entry to `status.history` on the `Application`, recording the `revision` (Git commit SHA or Helm chart version), `deployedAt` timestamp, and `id`.

`spec.revisionHistoryLimit` controls how many entries Argo CD retains (default `10`):

```yaml
spec:
  revisionHistoryLimit: 15
```

Inspect the deployment history from the CLI:

```bash
argocd app history payments-api
```

Example output:

```text
ID  DATE                           REVISION
12  2026-11-28 14:10:02 +0530 IST  4a91c0e8f21b3d9c7a12e4f50192837465abcdef
13  2026-12-01 09:42:18 +0530 IST  8f72b1d4e90a1c3f5b67d8e90123456789abcdef
14  2026-12-03 18:05:44 +0530 IST  c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0c1d2
```

### Rolling Back with `argocd app rollback`

To revert the cluster to history ID `13`:

```bash
argocd app rollback payments-api 13
```

> [!IMPORTANT]
> If `spec.syncPolicy.automated` is enabled, `argocd app rollback` **disables automated sync** on the `Application` before applying the older revision. Otherwise, Argo CD would immediately self-heal back to `HEAD` of `targetRevision`. Once the incident is stabilized, revert the bad commit in Git (`git revert`) and re-enable `automated` sync so Git remains the source of truth.

## Common Failure Modes

- **Setting `revisionHistoryLimit: 0`:** Disables history tracking completely, making `argocd app rollback` unusable during an outage. Keep at least `5`–`10` revisions.
- **Forgetting to re-enable automated sync after `argocd app rollback`:** Teams often roll back via CLI during an incident, fix the bug in Git, and wonder why the new commit did not deploy—because `spec.syncPolicy.automated` is still cleared.
- **Namespace label drift when `CreateNamespace=true` is omitted:** Defining `managedNamespaceMetadata` without `CreateNamespace=true` silently does nothing, leaving Pod Security Admission unenforced on new namespaces.
