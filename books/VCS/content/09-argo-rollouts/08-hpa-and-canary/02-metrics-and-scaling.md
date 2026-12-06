---
title: Metrics Server and Canary Scaling
---

# Metrics Server and Canary Scaling

When a `HorizontalPodAutoscaler` (`autoscaling/v2`) targets an Argo `Rollout`, it reads pod utilization from the Kubernetes Metrics API (`metrics.k8s.io/v1beta1`), computes a desired replica count, and patches the Rollout's `/scale` subresource. Because a canary deployment runs two `ReplicaSet` objects simultaneously under the same `Rollout` selector, metrics aggregation and replica calculation behave differently than they do for a standard `Deployment`.

## How Metrics Server Feeds HPA for a Rollout

`metrics-server` scrapes CPU and memory usage from each node's `kubelet` Summary API on a 15-second to 60-second interval and exposes those samples through an aggregated API server (`metrics.k8s.io/v1beta1`). The `kube-controller-manager` HPA controller queries that API every `--horizontal-pod-autoscaler-sync-period` (15 seconds by default) using the Rollout's `status.selector`.

```text
kubelet (/stats/summary)
   │
   ▼ (15s scrape)
metrics-server (metrics.k8s.io/v1beta1)
   │
   ▼ (15s sync)
HPA Controller ──► reads Rollout /scale (status.replicas, status.selector)
   │
   ▼ (writes spec.replicas)
Argo Rollouts Controller ──► splits spec.replicas across Stable + Canary RS
```

The `Rollout` CRD implements the Kubernetes `/scale` subresource. When HPA patches `spec.replicas` on the `Rollout`, the Argo Rollouts controller reconciles that new total across the stable and canary `ReplicaSet` objects according to the active canary step weights and scaling rules.

> [!IMPORTANT]
> Every container in the `Rollout` pod template must define `resources.requests.cpu` (or `memory`, if scaling on memory). Without a resource request, HPA cannot compute a utilization percentage and leaves the metric in an `Unknown` state, halting autoscaling for both stable and canary pods.

## Configuring HPA Against a Rollout

An `autoscaling/v2` `HorizontalPodAutoscaler` targets a `Rollout` by setting `scaleTargetRef.apiVersion` to `argoproj.io/v1alpha1` and `scaleTargetRef.kind` to `Rollout`.

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: checkout-api-hpa
  namespace: production
spec:
  scaleTargetRef:
    apiVersion: argoproj.io/v1alpha1
    kind: Rollout
    name: checkout-api
  minReplicas: 4
  maxReplicas: 40
  behavior:
    scaleUp:
      stabilizationWindowSeconds: 30
      policies:
        - type: Percent
          value: 50
          periodSeconds: 60
    scaleDown:
      stabilizationWindowSeconds: 300
      policies:
        - type: Pods
          value: 2
          periodSeconds: 60
  metrics:
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          averageUtilization: 70
```

Setting `behavior.scaleDown.stabilizationWindowSeconds: 300` prevents HPA from aggressively removing pods during transient dips while a canary step is paused for analysis.

### Verifying Metrics Collection and `/scale`

Confirm that `metrics-server` is returning pod samples and that the `Rollout` `/scale` subresource reports the expected selector before running a canary:

```bash
# Verify metrics-server is serving live pod metrics
kubectl get --raw /apis/metrics.k8s.io/v1beta1/namespaces/production/pods | head -c 500

# Inspect current pod CPU and memory usage
kubectl top pods -n production -l app=checkout-api

# Inspect the Rollout /scale subresource that HPA reads and patches
kubectl get --raw /apis/argoproj.io/v1alpha1/namespaces/production/rollouts/checkout-api/scale
```

The `/scale` response includes `spec.replicas`, `status.replicas`, and `status.selector`. HPA uses `status.selector` to list all pods belonging to both the stable and canary `ReplicaSet` objects.

## How Replica Splits Interact with HPA

How Argo Rollouts translates HPA's `spec.replicas` into stable and canary pod counts depends on whether a traffic router is configured.

| Strategy Mode | Stable RS Replicas | Canary RS Replicas | HPA Denominator |
| --- | --- | --- | --- |
| Basic canary (no traffic router) | `ceil(spec.replicas * (100 - weight) / 100)` | `ceil(spec.replicas * weight / 100)` | Sum of stable + canary pods |
| Traffic-routed canary (default) | `spec.replicas` | `spec.replicas` (or `setCanaryScale`) | Sum of stable + canary pods |
| Traffic-routed + `dynamicStableScale: true` | Scaled down as traffic shifts | `setCanaryScale` or traffic weight | Sum of stable + canary pods |

In a basic canary without a traffic router, pod count *is* the traffic split. If HPA sets `spec.replicas: 10` and the canary is at `setWeight: 20`, Argo Rollouts maintains 8 stable pods and 2 canary pods.

In a traffic-routed canary (using Istio, Gateway API, NGINX, or AWS ALB) without `setCanaryScale`, Argo Rollouts keeps the stable `ReplicaSet` at 100% of `spec.replicas` by default so an abort requires zero scale-up delay. If HPA sets `spec.replicas: 10` and `setWeight: 20`, you can end up with 10 stable pods and 2 (or up to 10) canary pods running simultaneously. Because HPA averages CPU across all pods matching `status.selector`, adding idle or lightly loaded canary pods lowers the average utilization seen by HPA and can trigger premature scale-down of the stable fleet.

> [!WARNING]
> When a canary revision has significantly higher or lower CPU efficiency than the stable revision, HPA's single average across both `ReplicaSet` objects masks the difference. A CPU-hungry canary at 10% weight can raise the fleet average slightly without triggering scale-up, while an idle canary fleet at 50% scale can trick HPA into scaling down the stable pods that are still serving 90% of traffic.

## Failure Modes and Diagnostics

### HPA Reports `<unknown>` Utilization

When `kubectl get hpa` shows `<unknown>/70%`, check three causes in order:

1. **Missing resource requests**: Any sidecar (such as an Envoy proxy) or init-like native sidecar without `resources.requests.cpu` causes HPA to ignore the entire pod's metric calculation.
2. **Unready canary pods**: HPA excludes pods that are not `Ready` or are still within `--horizontal-pod-autoscaler-cpu-initialization-period` (default 5 minutes) when computing scale-up, which can stall scaling during rapid canary steps.
3. **Kubelet TLS errors in local or self-managed clusters**: If `metrics-server` logs `x509: certificate signed by unknown authority` or `cannot validate certificate`, verify node kubelet serving certificates or, in non-production lab clusters only, pass `--kubelet-insecure-tls` to the `metrics-server` deployment.

### Scale Thrashing During Canary Steps

If `spec.replicas` oscillates while a rollout progresses through `setWeight` steps:

- **Symptom**: `kubectl describe hpa checkout-api-hpa` shows alternating `SuccessfulRescale` events every 1–2 minutes during a rollout.
- **Cause**: Changing `setWeight` alters the total pod count (for example, rounding up `ceil()` on both stable and canary `ReplicaSet`s), which shifts the average CPU across pods and causes HPA to react immediately.
- **Fix**: Increase `behavior.scaleDown.stabilizationWindowSeconds` (300s or longer) and use [`setCanaryScale`](03-setcanaryscale.md) with `dynamicStableScale: true` when using a traffic router so total pod count remains predictable across steps.

### HPA Overwrites Manual `kubectl scale`

Running `kubectl scale rollout checkout-api --replicas=12` while an HPA is active produces a temporary change that the HPA controller reverts on its next 15-second sync loop. To adjust capacity while HPA is attached, patch `minReplicas` on the `HorizontalPodAutoscaler` or pause autoscaling before manual intervention.

For the underlying mechanics of why replica counts and traffic weights conflict under autoscaling, see [The HPA Problem](01-hpa-problem.md). To control canary pod counts independently of traffic weights, continue to [setCanaryScale](03-setcanaryscale.md).
