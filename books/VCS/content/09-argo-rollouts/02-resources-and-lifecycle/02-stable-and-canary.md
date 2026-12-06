---
title: Stable and Canary Versions
---
# Stable and Canary Versions

During an update, a `Rollout` maintains two active `ReplicaSet`s: the `stable` revision serving baseline production traffic and the `canary` revision receiving a controlled slice of requests. Understanding how the controller maps pods to services and scales both `ReplicaSet`s prevents capacity spikes and dropped connections.

## Pod Isolation via `rollouts-pod-template-hash`

When a `Rollout` creates a `ReplicaSet`, it adds `rollouts-pod-template-hash` to the `ReplicaSet`'s selector and pod labels. You can inspect both revisions directly with `kubectl`:

```bash
kubectl get rs -n payments -l app=checkout-api \
  -o custom-columns=NAME:.metadata.name,HASH:.metadata.labels.rollouts-pod-template-hash,DESIRED:.spec.replicas,READY:.status.readyReplicas
```

Example output mid-canary:

```text
NAME                      HASH         DESIRED   READY
checkout-api-6d8f9c7b4d   6d8f9c7b4d   4         4
checkout-api-7f9a2b1c8e   7f9a2b1c8e   1         1
```

In `Rollout.status`, `stableRS` holds `6d8f9c7b4d` (the previous healthy hash) while `currentPodHash` holds `7f9a2b1c8e`.

## Traffic Splitting Modes

### 1. Replica-Based Splitting (No TrafficRouter)

If `spec.strategy.canary.trafficRouting` is omitted, Argo Rollouts uses Kubernetes `Service` round-robin load balancing across all ready pods. When `steps` specifies `setWeight: 25` on a 4-replica `Rollout`, the controller calculates:

- Canary replicas: `round(4 * 0.25) = 1`
- Stable replicas: `4 - 1 = 3` (or `4` if `maxSurge` allows temporarily keeping all stable pods)

Replica-based splitting is simple and requires no ingress or mesh integration, but granularity is bounded by `replicas`. On a 2-replica service, `setWeight: 10` rounds to `1` canary pod—delivering 50% of traffic, not 10%.

### 2. Service-Based + TrafficRouter Splitting

When `trafficRouting` is configured (Gateway API `HTTPRoute`, Istio `VirtualService`, NGINX `Ingress`, or AWS ALB), you define `stableService` and `canaryService`:

```yaml
spec:
  strategy:
    canary:
      canaryService: checkout-api-canary
      stableService: checkout-api-stable
      trafficRouting:
        gatewayAPI:
          httpRoute: checkout-api-route
          namespace: payments
      steps:
        - setWeight: 5
        - pause: { duration: 5m }
```

The controller mutates the `spec.selector` of both `Service`s in place:

- `checkout-api-stable` gets `rollouts-pod-template-hash: 6d8f9c7b4d`
- `checkout-api-canary` gets `rollouts-pod-template-hash: 7f9a2b1c8e`

Because the `Service`s select disjoint pod sets, `setWeight: 5` sends exactly 5% of requests to the canary `Service` even if `canary` has 1 pod and `stable` has 4 pods (a 20% pod ratio).

> [!WARNING]
> Do not manage `spec.selector.rollouts-pod-template-hash` in Git on `stableService` or `canaryService`. Let Argo Rollouts own that selector key; in Argo CD, configure `ignoreDifferences` for `/spec/selector/rollouts-pod-template-hash` if using `ServerSideDiff` or strict sync checks.

## Capacity and Drain Controls

Three fields govern how `stable` and `canary` `ReplicaSet`s scale and terminate:

| Field | Default | Purpose |
| --- | --- | --- |
| `dynamicStableScale` | `false` | Scales down `stable` pods proportionally as `setWeight` increases when using a `TrafficRouter` |
| `scaleDownDelaySeconds` | `30` | Waits before scaling down the old `ReplicaSet` after promotion so `EndpointSlice` updates propagate |
| `abortScaleDownDelaySeconds` | `30` | Waits before scaling down the aborted `canary` `ReplicaSet` after `abort` |

Enabling `dynamicStableScale: true` saves cluster CPU/memory during large rollouts (for example, 100-pod services), because at 50% traffic weight the stable `ReplicaSet` shrinks to 50% of `spec.replicas`. The trade-off is slower recovery on abort: `stable` pods must be recreated and pass readiness probes before `stable` returns to full capacity.

## Failure Modes

- **Setting `scaleDownDelaySeconds: 0`:** As soon as traffic shifts to 100% canary or aborts back to 100% stable, scaling the displaced `ReplicaSet` to `0` immediately races with `kube-proxy` iptables/IPVS or Envoy `EDS` updates, producing transient `502 Bad Gateway` or `503 Service Unavailable` responses. Keep the default `30` seconds (or higher on slow meshes).
- **Missing `canaryService` / `stableService`:** Defining `trafficRouting` without both service names causes the `Rollout` to enter `InvalidSpec` and stall before creating the canary `ReplicaSet`.
- **Pod `preStop` shorter than endpoint propagation:** Even with `scaleDownDelaySeconds: 30`, once a pod begins terminating, add a `preStop` sleep (`sleep 5`–`10`) and adequate `terminationGracePeriodSeconds` so in-flight HTTP requests finish cleanly.

With stable and canary `ReplicaSet`s isolated, the next step is automating verification using [AnalysisTemplates and Experiments](03-analysis-and-experiments.md).
