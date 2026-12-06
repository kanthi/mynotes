---
title: setCanaryScale
---

# setCanaryScale

`setCanaryScale` decouples the number of pods in a canary `ReplicaSet` from the percentage of traffic routed to it (`setWeight`). It applies only when a `Rollout` uses a traffic router (such as Istio, Gateway API, NGINX Ingress, or AWS Load Balancer Controller), because without a traffic router, pod count is the only mechanism controlling traffic distribution.

## Why Traffic Weight and Pod Count Must Be Separate

Consider a service running 20 replicas under `HorizontalPodAutoscaler` management:

- **Early validation (`setWeight: 5`)**: Routing 5% of traffic does not require 5% of 20 pods if you only want a single canary pod for smoke testing, or conversely, if the service runs 4 replicas, 5% of 4 rounds up to 1 pod (25% of capacity).
- **Zero-traffic dark launch (`setWeight: 0`)**: You may want 2 canary pods running and passing readiness probes or receiving mirrored/header-routed synthetic traffic before shifting any production weight.
- **High-traffic canary (`setWeight: 50`)**: If the canary receives half of all production requests, pinning it to 1 pod causes immediate CPU saturation and 503 errors. The canary pod count must scale proportionally with `setWeight` or be sized explicitly.

`setCanaryScale` gives each step explicit control over canary capacity without distorting the traffic split.

## `setCanaryScale` Fields and Semantics

Inside `spec.strategy.canary.steps[]`, `setCanaryScale` accepts three mutually exclusive sizing fields:

| Field | Type | Behavior |
| --- | --- | --- |
| `replicas` | `integer` | Pins the canary `ReplicaSet` to an exact pod count regardless of `spec.replicas` or `setWeight`. |
| `weight` | `integer` (0–100) | Scales the canary `ReplicaSet` to a percentage of `spec.replicas`, independent of `setWeight`. |
| `matchTrafficWeight` | `boolean` | Sets the canary `ReplicaSet` scale percentage equal to the current `setWeight` value. |

> [!NOTE]
> `setCanaryScale` is sticky across subsequent steps. Once a step sets `setCanaryScale: { replicas: 1 }`, that setting remains active until a later step overrides it with a new `setCanaryScale` block (for example, `matchTrafficWeight: true`).

## Production Step Sequence Example

The following `Rollout` uses Istio traffic routing, `dynamicStableScale: true`, and `setCanaryScale` to run a 1-pod dark launch, test with 5% traffic on 1 pod, and then match pod capacity to traffic weight at 25% and 50%:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: payment-service
  namespace: production
spec:
  replicas: 10
  selector:
    matchLabels:
      app: payment-service
  template:
    metadata:
      labels:
        app: payment-service
    spec:
      containers:
        - name: payment-service
          image: ghcr.io/acme/payment-service:v2.4.0
          ports:
            - containerPort: 8080
          resources:
            requests:
              cpu: 250m
              memory: 256Mi
  strategy:
    canary:
      canaryService: payment-service-canary
      stableService: payment-service-stable
      dynamicStableScale: true
      trafficRouting:
        istio:
          virtualService:
            name: payment-service-vsvc
            routes:
              - primary
      steps:
        # Step 1: Start 1 canary pod with 0% production traffic for header-based QA
        - setCanaryScale:
            replicas: 1
        - setWeight: 0
        - pause: { duration: 2m }

        # Step 2: Shift 5% traffic while keeping canary pinned at 1 pod
        - setWeight: 5
        - pause: { duration: 5m }

        # Step 3: Match canary pod percentage to traffic weight as load increases
        - setCanaryScale:
            matchTrafficWeight: true
        - setWeight: 25
        - pause: { duration: 5m }

        # Step 4: Scale to 50% traffic and 50% pods
        - setWeight: 50
        - pause: { duration: 5m }
```

With `spec.replicas: 10` and `dynamicStableScale: true`, the replica counts evolve across the steps as follows:

| Step | `setWeight` | `setCanaryScale` | Canary Pods | Stable Pods | Total Pods |
| --- | --- | --- | --- | --- | --- |
| Step 1 | `0%` | `replicas: 1` | 1 | 10 | 11 |
| Step 2 | `5%` | (inherited `replicas: 1`) | 1 | 10 (or 9 if traffic-scaled) | 11 |
| Step 3 | `25%` | `matchTrafficWeight: true` | 3 (`ceil(10 * 0.25)`) | 8 (`ceil(10 * 0.75)`) | 11 |
| Step 4 | `50%` | (inherited `matchTrafficWeight: true`) | 5 | 5 | 10 |

Inspect the active replica split and step index during a rollout:

```bash
kubectl argo rollouts get rollout payment-service -n production --watch
```

## Interaction with `dynamicStableScale` and HPA

`dynamicStableScale` controls whether the stable `ReplicaSet` scales down as traffic moves to the canary:

- **`dynamicStableScale: false` (default)**: The stable `ReplicaSet` stays at 100% of `spec.replicas` throughout the rollout. If `setCanaryScale` is `matchTrafficWeight: true` and `setWeight: 50`, total cluster footprint temporarily reaches 150% of `spec.replicas`. The advantage is instantaneous rollback: shifting `setWeight` back to `0` hits warm stable pods with zero cold-start latency.
- **`dynamicStableScale: true`**: Argo Rollouts reduces stable replicas proportionally to `100 - setWeight`. This caps total pod count near 100% of `spec.replicas`, which is essential for memory-heavy workloads or clusters without spare node capacity. The tradeoff is that an abort at `setWeight: 50` must scale the stable `ReplicaSet` back up from 50% to 100%, which can take tens of seconds if nodes must autoscale.

When an HPA is attached alongside `setCanaryScale`:

1. **Pinned `replicas` (`setCanaryScale: { replicas: 1 }`)**: If traffic spikes during Step 2, HPA increases `spec.replicas` on the `Rollout`, which scales up the stable `ReplicaSet`, while the canary `ReplicaSet` remains fixed at 1 pod.
2. **Proportional `matchTrafficWeight: true`**: HPA scaling `spec.replicas` from 10 to 20 automatically scales the canary from 5 pods to 10 pods and the stable from 5 pods to 10 pods at `setWeight: 50`.

> [!WARNING]
> Never leave `setCanaryScale: { replicas: 1 }` active when `setWeight` reaches 25% or higher on a high-throughput service. Because traffic routing sends real requests to the single canary pod regardless of its capacity, that pod will saturate, fail readiness probes, and drop traffic until the step is aborted or `matchTrafficWeight: true` is applied.

## Failure Modes

### `setCanaryScale` Ignored Without a Traffic Router

If `trafficRouting` is omitted from `spec.strategy.canary`, Argo Rollouts ignores `setCanaryScale` or rejects the manifest during validation depending on controller version, because pod ratios are the only traffic-splitting mechanism available.

### Over-Provisioning Under `replicas` Greater Than `spec.replicas`

If HPA scales `spec.replicas` down to `minReplicas: 2` during off-peak hours while a rollout step has `setCanaryScale: { replicas: 4 }`, the canary `ReplicaSet` will still run 4 pods. Always ensure `setCanaryScale.replicas` is less than or equal to the HPA `minReplicas`, or prefer `setCanaryScale: { weight: ... }` and `matchTrafficWeight: true` for services with wide autoscaling ranges.

For details on how `metrics-server` and HPA calculate utilization across stable and canary pods, see [Metrics Server and Canary Scaling](02-metrics-and-scaling.md).
