---
title: HPA with Replica-Based Canaries
---

# HPA with Replica-Based Canaries

When a `Rollout` has no `trafficRouting` provider, Kubernetes `Service` load-balancing sends an equal share of requests to every ready pod. To achieve `setWeight: 10`, Argo Rollouts must size the `canary` `ReplicaSet` and `stable` `ReplicaSet` relative to `Rollout.spec.replicas`. When a `HorizontalPodAutoscaler` (`autoscaling/v2`) dynamically mutates `Rollout.spec.replicas`, discrete pod math produces surprising traffic percentages and scaling oscillations.

## The Replica-Split Math

In a replica-based canary without `setCanaryScale`, Argo Rollouts computes desired counts from `Rollout.spec.replicas` (`R`) and the current step's `setWeight` (`W`):

- `canaryDesired = round(R * W / 100)` (with a minimum of `1` pod whenever `W > 0` and `R > 0`, or rounded up depending on `maxUnavailable` / `maxSurge` bounds).
- `stableDesired = R - canaryDesired` (or kept at `R` when `maxSurge` permits extra canary pods without reducing `stable`).

Consider a `Rollout` paired with an HPA configured for `minReplicas: 2`, `maxReplicas: 20`, and a first canary step of `setWeight: 10`:

| HPA `Rollout.spec.replicas` | `canary` Pods | `stable` Pods | Actual Canary Traffic Share | Intended Weight |
| :--- | :--- | :--- | :--- | :--- |
| `2` (off-peak) | `1` | `1` (or `2` with surge) | **33% – 50%** | `10%` |
| `5` | `1` | `4` | **20%** | `10%` |
| `10` | `1` | `9` | **10%** | `10%` |
| `20` (peak) | `2` | `18` | **10%** | `10%` |

At off-peak traffic (`R = 2`), a `10%` canary step actually exposes **33% to 50%** of production traffic to the new release. If the canary crashes or leaks memory, the blast radius is 3x to 5x larger than intended.

## Production Configuration Example

Below is a replica-based `Rollout` and `HorizontalPodAutoscaler` (`autoscaling/v2`) configured to minimize capacity dips during steps:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: order-processor
  namespace: fulfillment
spec:
  # Omit spec.replicas or match HPA minReplicas so GitOps tools do not fight HPA
  revisionHistoryLimit: 3
  selector:
    matchLabels:
      app: order-processor
  template:
    metadata:
      labels:
        app: order-processor
    spec:
      containers:
        - name: processor
          image: ghcr.io/acme/order-processor:v3.2.0
          resources:
            requests:
              cpu: 200m
              memory: 256Mi
            limits:
              memory: 512Mi
          readinessProbe:
            httpGet:
              path: /readyz
              port: 8080
            initialDelaySeconds: 5
            periodSeconds: 5
  strategy:
    canary:
      maxSurge: "25%"
      maxUnavailable: 0
      steps:
        - setWeight: 10
        - pause: { duration: 3m }
        - setWeight: 25
        - pause: { duration: 5m }
        - setWeight: 50
        - pause: { duration: 5m }
---
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: order-processor-hpa
  namespace: fulfillment
spec:
  scaleTargetRef:
    apiVersion: argoproj.io/v1alpha1
    kind: Rollout
    name: order-processor
  minReplicas: 4
  maxReplicas: 24
  behavior:
    scaleUp:
      stabilizationWindowSeconds: 30
    scaleDown:
      stabilizationWindowSeconds: 300
  metrics:
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          averageUtilization: 70
```

Two details in this configuration directly protect against HPA collisions:

1. **`maxUnavailable: 0` with `maxSurge: "25%"`**: Prevents Argo Rollouts from terminating `stable` pods before `canary` pods pass `readinessProbe`. Without `maxUnavailable: 0`, scaling down `stable` while `canary` is still starting drops total ready capacity below HPA's target, triggering an unnecessary HPA scale-up spike.
2. **Omitting `spec.replicas` on the `Rollout` manifest**: When using Argo CD or Flux, leaving `spec.replicas` unset (or ignoring `/spec/replicas` in GitOps diffing) prevents GitOps reconciliation from resetting HPA's scaled replica count back to a static number.

> [!WARNING]
> Never set `maxUnavailable: 0` and `maxSurge: 0` together—Kubernetes rejects the update because zero pods can be added or removed, deadlocking the `Rollout`.

## Observing HPA and Rollout Interaction Live

Watch both the HPA target/current utilization and the Rollout's `stable`/`canary` split simultaneously during a release:

```bash
kubectl get hpa order-processor-hpa -n fulfillment -w
```

```bash
kubectl argo rollouts get rollout order-processor -n fulfillment --watch
```

Check `status.HPAReplicas` on the `Rollout` to confirm the `/scale` subresource matches HPA's `TARGETS` and `REPLICAS` columns:

```bash
kubectl get rollout order-processor -n fulfillment \
  -o jsonpath='{.spec.replicas}{" desired / "}{.status.HPAReplicas}{" hpaReplicas\n"}'
```

## Common Failure Modes and Mitigations

- **Low-`minReplicas` blast radius**: If `minReplicas` is `1` or `2`, `setWeight: 10` routes 50%–100% of traffic to the canary. Raise `minReplicas` (for example, to `5` or `10`) or adopt a traffic router (Istio, Gateway API, NGINX) so traffic percentage is decoupled from pod count.
- **Canary CPU regression triggers fleet-wide scale-up**: If a buggy canary consumes 4x CPU, HPA scales up `Rollout.spec.replicas`, which adds more `canary` pods alongside `stable` pods. Pair HPA with a background `AnalysisTemplate` that aborts on latency or error-rate regressions—see [Success, Failure, Aborts](../06-analysis-and-prometheus/02-success-failure-aborts.md).
- **HPA `minReplicas` > `0` vs. manual scale-down**: If you need fixed canary pod counts independent of HPA traffic scaling, use `setCanaryScale` as covered in [Controlling Canary Scale](03-setcanaryscale.md) and review [Metrics and Scaling](02-metrics-and-scaling.md).
