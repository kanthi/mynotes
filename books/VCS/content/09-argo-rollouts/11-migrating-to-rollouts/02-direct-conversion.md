---
title: Direct Conversion
---

# Direct Conversion

When you own the Kubernetes manifests (or internal Helm chart) and want a single `Rollout` resource without carrying a `0`-replica `Deployment` indefinitely, direct conversion replaces `apps/v1 Deployment` with `argoproj.io/v1alpha1 Rollout`.

## What Changes in the Manifest

A `Rollout` shares almost all of `Deployment`'s schema under `spec` (`replicas`, `selector`, `template`, `revisionHistoryLimit`, `minReadySeconds`, `progressDeadlineSeconds`), with two differences:

1. `apiVersion: argoproj.io/v1alpha1` and `kind: Rollout`.
2. `spec.strategy` uses `canary` or `blueGreen` instead of `RollingUpdate` / `Recreate`.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: orders-api
  namespace: production
spec:
  replicas: 4
  revisionHistoryLimit: 3
  selector:
    matchLabels:
      app: orders-api
  template:
    metadata:
      labels:
        app: orders-api
    spec:
      containers:
        - name: api
          image: ghcr.io/example/orders-api:3.1.0
          ports:
            - containerPort: 8080
  strategy:
    canary:
      steps:
        - setWeight: 20
        - pause: {duration: 2m}
        - setWeight: 50
        - pause: {duration: 2m}
```

## Zero-Downtime Cutover Procedure

Deleting a `Deployment` directly (`kubectl delete deployment orders-api`) cascades to its `ReplicaSet` and terminates all serving Pods before the new `Rollout` Pods become ready. Instead, perform a zero-downtime cutover using one of two sequences.

### Option A: Temporary Dual-Run, Then Delete Deployment

Because the `Service` selects on `app: orders-api` (shared by both the `Deployment` and the `Rollout`), you can run both side by side briefly:

```bash
# 1. Apply the new Rollout (uses the same app: orders-api selector)
kubectl apply -f orders-rollout.yaml

# 2. Wait until all Rollout Pods are Ready and Healthy
kubectl argo rollouts get rollout orders-api -n production --watch

# 3. Delete the old Deployment (Pods drain via Service endpoints)
kubectl delete deployment orders-api -n production
```

> [!NOTE]
> `Rollout` and `Deployment` are different resource kinds (`rollouts.argoproj.io` vs `deployments.apps`), so they can share the exact same `metadata.name` (`orders-api`) in the same namespace without colliding in Kubernetes etcd.

### Option B: Scale Down Deployment After Rollout Readiness (GitOps-Safe)

If your GitOps pipeline deletes the `Deployment` as soon as you replace it in Git, Argo CD `Prune=true` would delete the `Deployment` concurrently with creating the `Rollout`, causing a brief traffic dip while the `Rollout` Pods boot. To prevent that gap in GitOps:

1. **Commit 1:** Add `orders-rollout.yaml` alongside `orders-deployment.yaml` (or use `workloadRef` temporarily). Wait for sync and `Healthy` status.
2. **Commit 2:** Remove `orders-deployment.yaml` from Git and update any `HorizontalPodAutoscaler` `scaleTargetRef` to `kind: Rollout`.

## Converting `HorizontalPodAutoscaler` and `PodDisruptionBudget`

- **`PodDisruptionBudget`:** Matches Pod labels via `spec.selector.matchLabels`. No change is required if Pod labels remain identical.
- **`HorizontalPodAutoscaler`:** Targets the workload resource by `apiVersion` and `kind`. Update `scaleTargetRef`:

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: orders-api
  namespace: production
spec:
  scaleTargetRef:
    apiVersion: argoproj.io/v1alpha1
    kind: Rollout
    name: orders-api
  minReplicas: 4
  maxReplicas: 20
  metrics:
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          averageUtilization: 70
```

## Common Conversion Pitfalls

- **Leaving `spec.strategy.type: RollingUpdate` in place:** The `Rollout` CRD rejects `Deployment` strategy fields (`rollingUpdate`, `type: RollingUpdate`). Replace the entire `strategy:` block with `canary:` or `blueGreen:`.
- **Argo CD Prune race condition:** Replacing `Deployment` with `Rollout` in a single Git commit with `Prune=true` deletes the `Deployment` at the start of the sync wave before `Rollout` Pods pass readiness probes. Always split into two commits or use `workloadRef` as an intermediate step.
- **Kustomize `images` transformer:** Kustomize's built-in `images:` transformer recognizes `apps/v1 Deployment` by default; for `argoproj.io/v1alpha1 Rollout`, verify your Kustomize version or add a `configurations` field so `images:` rewrites `spec.template.spec.containers[*].image` on `Rollout` objects.
