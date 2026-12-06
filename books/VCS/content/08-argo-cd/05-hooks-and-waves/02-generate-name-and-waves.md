---
title: Names and Sync Waves
---

# Names and Sync Waves

Controlling *how* a hook is named and *which wave* it belongs to prevents Kubernetes `Job` immutability errors and race conditions between dependent resources.

## `metadata.name` vs. `metadata.generateName`

In Kubernetes, a `Job`'s `spec.template` and `spec.selector` are **immutable** once created. If you give a hook a static `metadata.name: db-migrate` without deleting the previous `Job` first, the second sync will fail when the container image tag changes:

```text
Job.batch "db-migrate" is invalid: spec.template: Invalid value: ...: field is immutable
```

There are two valid ways to avoid this collision:

### Pattern 1: `generateName` (Recommended for Auditability)

Replace `metadata.name` with `metadata.generateName`:

```yaml
apiVersion: batch/v1
kind: Job
metadata:
  generateName: db-migrate-
  annotations:
    argocd.argoproj.io/hook: PreSync
    argocd.argoproj.io/hook-delete-policy: HookSucceeded
```

Every sync creates a unique Kubernetes object such as `db-migrate-7x9k2`. Multiple runs never collide, and if a hook fails, the failed `Job` remains in the cluster for inspection even while a subsequent sync creates `db-migrate-m4p8q`.

> [!WARNING]
> If you use `generateName` **without** `HookSucceeded` (or a `ttlSecondsAfterFinished` on the `Job`), completed `Job` and `Pod` objects will accumulate in the namespace on every sync, eventually exhausting cluster Pod quotas or slowing down `kube-apiserver` list calls. Always set `spec.ttlSecondsAfterFinished` (for example, `86400` for 24 hours) when using `generateName` without `HookSucceeded`.

### Pattern 2: Static `name` + `BeforeHookCreation`

If external tooling or RBAC requires a predictable `Job` name:

```yaml
apiVersion: batch/v1
kind: Job
metadata:
  name: db-migrate
  annotations:
    argocd.argoproj.io/hook: PreSync
    argocd.argoproj.io/hook-delete-policy: BeforeHookCreation
```

Before applying `db-migrate`, Argo CD issues a `DELETE` for the existing `db-migrate` `Job` and waits for it to be removed from the API server before creating the new one.

> [!CAUTION]
> If the old `Job` has a finalizer that blocks deletion (or Pods stuck in `Terminating`), `BeforeHookCreation` will hang the sync until the old `Job` finishes terminating.

## Ordering Resources with Sync Waves

By default, every resource (and every hook) has a sync wave of `0`. You can override this with the `argocd.argoproj.io/sync-wave` annotation, whose value must be a quoted string containing a signed integer:

```yaml
metadata:
  annotations:
    argocd.argoproj.io/sync-wave: "-1"
```

### Ordering Rules

Argo CD sorts resources for execution using three keys in order:

1. **Phase:** `PreSync` -> `Sync` -> `PostSync` (or `SyncFail` on error)
2. **Sync Wave:** Ascending integer order (`-10`, `-1`, `0`, `1`, `5`, `100`)
3. **Kubernetes Kind & Name:** Within the exact same `(phase, wave)`, Argo CD applies resources in a built-in dependency order: `Namespace`, `NetworkPolicy`, `ResourceQuota`, `LimitRange`, `PodSecurityPolicy`, `PodDisruptionBudget`, `ServiceAccount`, `Secret`, `ConfigMap`, `StorageClass`, `PersistentVolume`, `PersistentVolumeClaim`, `CustomResourceDefinition`, `ClusterRole`, `ClusterRoleBinding`, `Role`, `RoleBinding`, `Service`, `DaemonSet`, `Pod`, `ReplicationController`, `ReplicaSet`, `Deployment`, `HorizontalPodAutoscaler`, `StatefulSet`, `Job`, `CronJob`, `Ingress`, `APIService`, and then remaining custom kinds alphabetically.

> [!NOTE]
> The built-in Kind order within a single wave only controls the order of `kubectl apply` calls—it does **not** wait for health between Kinds in the same wave. If Resource B needs Resource A to be **ready and serving** (not just created in etcd), put Resource A in a lower wave than Resource B.

## Multi-Wave Application Example

Consider a stateful application stack that requires a `Namespace` and `ExternalSecret` before the database starts, and a database ready before the API server boots:

```yaml
# Wave -2: Namespace & RBAC
apiVersion: v1
kind: Namespace
metadata:
  name: orders
  annotations:
    argocd.argoproj.io/sync-wave: "-2"
---
# Wave -1: Database StatefulSet (waits for PVC + Pods Ready)
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: orders-redis
  namespace: orders
  annotations:
    argocd.argoproj.io/sync-wave: "-1"
spec:
  serviceName: orders-redis
  replicas: 1
  # ...
---
# Wave 0 (default): Application Deployment
apiVersion: apps/v1
kind: Deployment
metadata:
  name: orders-api
  namespace: orders
  # No sync-wave annotation defaults to "0"
spec:
  replicas: 3
  # ...
---
# Wave 1: Ingress / HTTPRoute exposed only after orders-api Pods are Healthy
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: orders-api
  namespace: orders
  annotations:
    argocd.argoproj.io/sync-wave: "1"
spec:
  # ...
```

Execution sequence:

```text
Wave -2: Namespace "orders" created & Healthy
   │
   ▼
Wave -1: StatefulSet "orders-redis" applied ──► waits until readyReplicas == 1 (Healthy)
   │
   ▼
Wave  0: Deployment "orders-api" applied    ──► waits until availableReplicas == 3 (Healthy)
   │
   ▼
Wave  1: Ingress "orders-api" applied       ──► waits until LoadBalancer ingress populated
```

## Sync Waves Inside `PreSync` and `PostSync`

Waves work inside `PreSync` and `PostSync` phases too. For example, if you have two `PreSync` hooks where a backup snapshot must complete *before* the schema migration runs:

- Backup Job: `hook: PreSync`, `sync-wave: "-1"`
- Schema Migration Job: `hook: PreSync`, `sync-wave: "0"`

Argo CD waits for the backup Job in `(PreSync, -1)` to report `Healthy` before launching the migration Job in `(PreSync, 0)`.

## Verifying Wave Order Before Syncing

You can inspect how Argo CD groups resources into phases and waves using the CLI or UI:

```bash
argocd app get orders --show-operation
```

During a dry-run or live sync, the `Sync` operation status lists every resource with its evaluated `SYNC PHASE`, `SYNC WAVE`, and `HEALTH` state, allowing you to catch misplaced wave numbers (such as an unquoted integer `sync-wave: -1` rejected by Kubernetes schema validation) before they hit production.

> [!IMPORTANT]
> Kubernetes annotations must always be **strings**. Writing `argocd.argoproj.io/sync-wave: -1` without quotes is a YAML integer and will be rejected by the Kubernetes API server during apply. Always quote it: `"-1"`.

## Additional Resources

- [Sync Phases](01-sync-phases.md)
- [When a Hook Fails](03-hook-failures.md)
- [Hook Anti-Patterns](04-hook-anti-patterns.md)
