---
title: Application Health
---

# Application Health

Argo CD tracks two orthogonal axes for every `Application`: **Sync Status** (does the live cluster match Git?) and **Health Status** (are the running workloads actually working?). An application can be `Synced` and `Degraded` (the exact manifest from Git is deployed, but its Pods are in `CrashLoopBackOff`), or `OutOfSync` and `Healthy` (a new commit was pushed to Git, while the previous version is still serving traffic cleanly).

Understanding how Argo CD evaluates health—and how to customize it for Custom Resource Definitions (CRDs)—is critical for reliable automated syncs, sync waves, and rollback triggers.

## The Seven Health States

Every managed Kubernetes resource and every `Application` aggregates to one of seven health states:

| Health State | Meaning | Typical Cause |
| :--- | :--- | :--- |
| `Healthy` | Resource is 100% functional and reconciled | All replicas ready, Jobs succeeded, Services/Ingresses provisioned |
| `Progressing` | Resource is actively converging toward `Healthy` | Rolling update in flight, Pod pulling image, LoadBalancer provisioning IP |
| `Degraded` | Resource failed to reach a healthy state or hit a timeout | `ProgressDeadlineExceeded`, `ImagePullBackOff`, failed Job, missing PVC |
| `Suspended` | Resource is intentionally paused | `CronJob` with `spec.suspend: true`, paused Argo Rollout, or suspended Flux/custom resource |
| `Missing` | Resource exists in Git but not in the cluster | Application has not been synced yet, or resource was manually deleted |
| `Unknown` | Health assessment failed due to a script error or invalid state | Bug in a custom Lua health check or unreadable status |

### How Application Health Aggregates

An `Application`'s overall health is the **worst-case** health of its managed resources (excluding resources annotated with `argocd.argoproj.io/ignore-healthcheck: "true"` or hooks outside the active sync):

```text
Degraded > Progressing > Suspended > Missing > Unknown > Healthy
```

If 19 resources are `Healthy` and 1 `Deployment` is `Progressing`, the `Application` reports `Progressing`. If that `Deployment` exceeds its deadline and transitions to `Degraded`, the `Application` immediately transitions to `Degraded`.

## Built-In Resource Health Checks

Argo CD ships with built-in health assessors (written in Go and embedded Lua via the `gitops-engine` library) for core Kubernetes types and popular ecosystem CRDs:

- **Deployment:** Evaluates `status.observedGeneration == metadata.generation`, checks `Available` and `Progressing` conditions. If `Progressing` has `reason: ProgressDeadlineExceeded`, the Deployment is marked `Degraded`. Otherwise, if `updatedReplicas < replicas` or `availableReplicas < replicas`, it is `Progressing`.
- **StatefulSet:** Verifies `observedGeneration`, `updateRevision == currentRevision`, and `readyReplicas == replicas`.
- **DaemonSet:** Verifies `observedGeneration` and `numberReady == desiredNumberScheduled`.
- **Job:** Marked `Healthy` when `status.succeeded > 0` (or condition `Complete=True`), `Degraded` when condition `Failed=True`, and `Progressing` while active.
- **PersistentVolumeClaim:** `Healthy` when `status.phase == "Bound"`, `Progressing` when `"Pending"`, `Degraded` when `"Lost"`.
- **Service (LoadBalancer):** `Progressing` until `status.loadBalancer.ingress` contains at least one IP or hostname, then `Healthy`.
- **Ingress:** `Progressing` until `status.loadBalancer.ingress` is populated.

> [!NOTE]
> For **unrecognized Custom Resource Definitions (CRDs)** that do not have a built-in or custom health check, Argo CD defaults to reporting `Healthy` immediately upon creation. This means a sync wave or hook waiting on a custom operator resource (such as a managed database or certificate) will proceed before the operator has finished reconciling unless you write a custom health check.

## Writing Custom Lua Health Checks

When deploying CRDs (such as Crossplane compositions, CNPG `Cluster` objects, or internal platform operators), you can define custom health logic in the `argocd-cm` ConfigMap using Lua under `resource.customizations.health.<group>_<Kind>`.

The Lua script receives a global table `obj` representing the live Kubernetes object and must return a table `hs` with `status` (one of the valid health strings) and an optional human-readable `message`:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: argocd-cm
  namespace: argocd
data:
  resource.customizations.health.postgresql.cnpg.io_Cluster: |
    hs = {}
    if obj.status ~= nil then
      if obj.status.phase == "Cluster in healthy state" then
        hs.status = "Healthy"
        hs.message = obj.status.phase
        return hs
      end
      if obj.status.conditions ~= nil then
        for i, condition in ipairs(obj.status.conditions) do
          if condition.type == "Ready" and condition.status == "False" then
            hs.status = "Degraded"
            hs.message = condition.message
            return hs
          end
        end
      end
      hs.status = "Progressing"
      hs.message = obj.status.phase or "Waiting for PostgreSQL cluster"
      return hs
    end
    hs.status = "Progressing"
    hs.message = "Waiting for status"
    return hs
```

### Standard `conditions` Pattern

Most modern Kubernetes operators follow the standard `status.conditions` convention (`Ready`, `Synced`, `Healthy`). A defensive Lua script always checks for `nil` at every nesting level, because newly created resources have no `status` block until the controller's first reconcile:

```lua
hs = {}
if obj.status == nil or obj.status.conditions == nil then
  hs.status = "Progressing"
  hs.message = "Waiting for controller status"
  return hs
end

for _, condition in ipairs(obj.status.conditions) do
  if condition.type == "Ready" then
    if condition.status == "True" then
      hs.status = "Healthy"
      hs.message = condition.message or "Resource is Ready"
      return hs
    elseif condition.status == "False" then
      -- Distinguish transient reconciliation from terminal failure if reason is available
      if condition.reason == "ReconcileError" or condition.reason == "InvalidSpec" then
        hs.status = "Degraded"
      else
        hs.status = "Progressing"
      end
      hs.message = condition.message or condition.reason
      return hs
    end
  end
end

hs.status = "Progressing"
hs.message = "Ready condition not yet reported"
return hs
```

## Testing Custom Health Checks Locally

Never deploy a Lua health check straight to production `argocd-cm` without validating it against real resource snapshots. A syntax error or `nil` dereference in Lua turns every matching resource `Unknown`.

Use the `argocd admin settings resource-overrides health` command to test your `argocd-cm` against a captured YAML manifest:

```bash
# Capture a live CRD instance
kubectl get cluster.postgresql.cnpg.io app-db -n prod -o yaml > /tmp/app-db.yaml

# Test the Lua health check defined in your local argocd-cm.yaml
argocd admin settings resource-overrides health /tmp/app-db.yaml \
  --argocd-cm-path ./argocd-cm.yaml
```

Expected output:

```text
STATUS: Healthy
MESSAGE: Cluster in healthy state
```

## Ignoring Health on Specific Resources

Sometimes a resource is intentionally non-blocking or managed in a way where its health should not degrade the parent `Application`—for example, a best-effort `Job` or a `Service` of type `LoadBalancer` in a bare-metal cluster without MetalLB.

Add the `ignore-healthcheck` annotation to that specific manifest:

```yaml
apiVersion: v1
kind: Service
metadata:
  name: internal-debug-lb
  annotations:
    argocd.argoproj.io/ignore-healthcheck: "true"
spec:
  type: LoadBalancer
  ports:
    - port: 8080
```

> [!CAUTION]
> Use `ignore-healthcheck: "true"` sparingly. If you annotate a critical `Deployment` or `StatefulSet`, Argo CD will report the `Application` as `Healthy` even when all Pods are crashing, defeating automated health-gated sync waves and alerting.

## Health Failure Modes in Production

1. **Infinite `Progressing` on Deployments:** By default, Kubernetes sets `spec.progressDeadlineSeconds: 600` (10 minutes). If a Pod is stuck in `ImagePullBackOff` or `CrashLoopBackOff`, the `Deployment` remains `Progressing` for 10 full minutes before transitioning to `Degraded`. In CI/CD pipelines that wait for `argocd app wait --health`, this stalls deployments for 10 minutes unless `progressDeadlineSeconds` is tuned appropriately (for example, `120`–`300` seconds for fast-booting microservices).
2. **LoadBalancer `Service` stuck in `Progressing`:** On clusters without a cloud controller manager or MetalLB, a `LoadBalancer` service never receives `status.loadBalancer.ingress`, pinning the entire `Application` in `Progressing` forever.
3. **CRD without a health check advancing sync waves early:** If Wave 0 creates a `Certificate` or `Database` CRD without a custom health check, Argo CD treats it as `Healthy` milliseconds after `kubectl apply` and immediately starts Wave 1, causing application Pods to crash waiting for secrets or schemas that do not exist yet.
4. **Helm `test` Pods or Completed `Job`s left behind:** A failed `Job` kept in the cluster keeps the `Application` `Degraded` even after a newer commit fixes the issue, unless the `Job` is replaced (for example, via `generateName` or a hook deletion policy).

## Additional Resources

- [Diff Algorithms](03-diff-algorithms.md)
- [Sync Phases](../05-hooks-and-waves/01-sync-phases.md)
- [When a Hook Fails](../05-hooks-and-waves/03-hook-failures.md)
