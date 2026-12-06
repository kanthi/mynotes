---
title: Rollout vs Deployment
---
# Rollout vs Deployment

A `Rollout` shares almost its entire pod-scheduling schema with a Kubernetes `Deployment`, making migration straightforward, but replaces `spec.strategy.rollingUpdate` with progressive delivery primitives (`canary` or `blueGreen`) and richer operational controls.

## Schema Comparison

| Capability | `apps/v1` `Deployment` | `argoproj.io/v1alpha1` `Rollout` |
| --- | --- | --- |
| Pod template & labels | `spec.template` | `spec.template` (or `spec.workloadRef`) |
| Replica count & HPA target | `spec.replicas`, `scale` subresource | `spec.replicas`, `scale` subresource |
| Update strategies | `RollingUpdate`, `Recreate` | `canary`, `blueGreen` |
| Traffic weight control | Coupled to `maxSurge` / `maxUnavailable` | Decoupled via `setWeight` + `TrafficRouter` |
| Automated metric gates | Readiness probes only | `AnalysisTemplate` / `ClusterAnalysisTemplate` |
| Manual / timed gates | None (`kubectl rollout pause` is coarse) | `pause` steps with durations or manual `promote` |
| Rollback on failure | Manual `kubectl rollout undo` | Automatic `abort` on `AnalysisRun` failure |
| CLI management | `kubectl rollout` | `kubectl argo rollouts` |

## Side-by-Side Manifests

A standard `Deployment` scales pods in batches controlled by `maxSurge` and `maxUnavailable`:

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: checkout-api
  namespace: payments
spec:
  replicas: 4
  revisionHistoryLimit: 5
  selector:
    matchLabels:
      app: checkout-api
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 1
      maxUnavailable: 0
  template:
    metadata:
      labels:
        app: checkout-api
    spec:
      containers:
        - name: api
          image: ghcr.io/example/checkout-api:1.4.0
          ports:
            - containerPort: 8080
          readinessProbe:
            httpGet:
              path: /healthz
              port: 8080
            periodSeconds: 5
```

Converting that workload to a `Rollout` keeps `replicas`, `selector`, and `template` intact while replacing `strategy`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: checkout-api
  namespace: payments
spec:
  replicas: 4
  revisionHistoryLimit: 5
  selector:
    matchLabels:
      app: checkout-api
  strategy:
    canary:
      maxSurge: 1
      maxUnavailable: 0
      steps:
        - setWeight: 20
        - pause: { duration: 2m }
        - setWeight: 50
        - pause: {}
  template:
    metadata:
      labels:
        app: checkout-api
    spec:
      containers:
        - name: api
          image: ghcr.io/example/checkout-api:1.4.0
          ports:
            - containerPort: 8080
          readinessProbe:
            httpGet:
              path: /healthz
              port: 8080
            periodSeconds: 5
```

> [!NOTE]
> `Rollout` supports `spec.strategy.canary.maxSurge` and `maxUnavailable` with the same semantics as `Deployment`, governing how many pods may be created or removed during replica-count transitions within a step.

## Operational Differences in Production

### CLI and Subresource Behavior

`kubectl rollout status deployment/checkout-api` exits as soon as new pods pass their `readinessProbe`. A `Rollout` may pass pod readiness in 10 seconds and still remain in `Paused` for hours awaiting metric verification or manual approval. Use the Argo Rollouts plugin to inspect and control progression:

```bash
kubectl argo rollouts get rollout checkout-api -n payments --watch
kubectl argo rollouts promote checkout-api -n payments
kubectl argo rollouts abort checkout-api -n payments
kubectl argo rollouts undo checkout-api -n payments
```

### GitOps Health Semantics

GitOps controllers such as Argo CD evaluate `Rollout.status.phase` directly:

- `Healthy` maps to `Healthy` (sync complete).
- `Paused` maps to `Suspended` (distinct from `Progressing` and `Degraded`), signaling that the rollout is intentionally waiting at a gate rather than stuck.
- `Degraded` maps to `Degraded` (aborted or deadline exceeded), triggering alerting without requiring a manual `git revert` to restore stable traffic.

## Failure Modes When Migrating from Deployment

- **Dual-controller pod adoption:** Applying a `Rollout` without deleting or scaling down the existing `Deployment` causes both controllers to reconcile pods matching `app: checkout-api`, resulting in erratic replica counts and failed traffic splits.
- **Missing `rollouts` RBAC or CRD version drift:** Automated CI pipelines that run `kubectl rollout restart` fail on `Rollout` resources; replace those calls with `kubectl argo rollouts restart checkout-api -n payments`.
- **HPA `scaleTargetRef` mismatch:** An existing `HorizontalPodAutoscaler` pointing to `kind: Deployment` stops scaling the workload once the `Deployment` is removed. Update `spec.scaleTargetRef` to `apiVersion: argoproj.io/v1alpha1` and `kind: Rollout`.

Next, examine how a `Rollout` isolates and scales the two `ReplicaSet`s during a transition in [Stable and Canary Versions](02-stable-and-canary.md).
