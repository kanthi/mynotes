---
title: Replica-Based vs Traffic-Based
---

# Replica-Based vs Traffic-Based

Choosing between replica-based and traffic-based canaries determines your minimum blast radius, pod compute overhead, and how long-lived connections behave during a rollout.

## Side-by-Side Comparison

| Capability | Replica-Based Canary | Traffic-Based Canary (Istio / Mesh / Ingress) |
| :--- | :--- | :--- |
| **Routing mechanism** | L4 `kube-proxy` endpoint distribution across `Ready` pods. | L7 proxy (`VirtualService`, `HTTPRoute`, or Ingress annotations). |
| **Minimum canary weight** | `1 / total_replicas` (for `4` pods, `25%`). | `1%` (or `0%` for dark launches) regardless of replica count. |
| **Pod overhead for 5% canary** | Requires `20` total pods (`19` stable + `1` canary). | `1` canary pod alongside any number of stable pods. |
| **HTTP/2 & gRPC rebalancing** | Existing TCP connections stay pinned to old pods. | Envoy rebalances individual L7 requests on every weight change. |
| **Header-based QA routing** | Not possible without a separate `Service`. | Native via `VirtualService` header match rules before public traffic. |
| **Operational dependencies** | Core Kubernetes only (`Service` + `Rollout`). | Service mesh or L7 ingress controller + RBAC + GitOps diff ignores. |

## Decoupling Pod Count with `setCanaryScale`

In traffic-based mode, Argo Rollouts defaults to scaling the canary `ReplicaSet` to `1` pod (or a count proportional to `setWeight` depending on `dynamicStableScale`), which can be dangerous under high load. If `stable` runs `40` pods handling `20,000` RPS and you set `setWeight: 10`, sending `2,000` RPS to a single canary pod will saturate its CPU and trigger false-positive latency aborts.

Use `setCanaryScale` to size the canary `ReplicaSet` for **capacity** independently of `setWeight`:

```yaml
strategy:
  canary:
    stableService: checkout-stable
    canaryService: checkout-canary
    trafficRouting:
      istio:
        virtualService:
          name: checkout-vs
          routes:
            - primary
    steps:
      - setCanaryScale:
          replicas: 4
      - setWeight: 10
      - pause:
          duration: 5m
      - setCanaryScale:
          matchTrafficWeight: true
      - setWeight: 50
      - pause:
          duration: 5m
```

- **`replicas: 4`**: Launches `4` canary pods before shifting `10%` of traffic, ensuring each canary pod receives the same per-pod RPS as a stable pod (`2,000 / 4 = 500` RPS).
- **`matchTrafficWeight: true`**: Restores automatic scaling (`round(spec.replicas * setWeight / 100)`) for later steps so `setWeight: 50` scales the canary to `50%` of `spec.replicas`.
- **`weight: 20`**: Alternatively, `setCanaryScale: { weight: 20 }` sizes the canary `ReplicaSet` to `20%` of `spec.replicas` while `setWeight` stays at `5%`.

> [!TIP]
> You can also set `setCanaryScale: { replicas: 1 }` followed by `setWeight: 0` and `pause: {}` to run smoke tests or header-routed internal traffic against a live canary pod before exposing any production user traffic.

### Saving Capacity with `dynamicStableScale`

By default with `trafficRouting`, the stable `ReplicaSet` stays at `100%` of `spec.replicas` throughout the canary so an `abort` can immediately absorb `100%` of traffic without waiting for pods to boot. If cluster capacity is tight and your pods start quickly, setting `spec.strategy.canary.dynamicStableScale: true` scales the stable `ReplicaSet` down to `100% - setWeight` as the canary progresses, trading instant rollback headroom for lower peak pod count.

## When to Use Each Strategy

**Use replica-based canaries when:**
- Your service runs `10+` replicas in production and `10%`–`25%` increments are an acceptable initial blast radius.
- The workload has no service mesh or L7 ingress (for example, internal cluster workers or simple REST APIs).
- You want zero external controller dependencies and simpler GitOps manifests.

**Use traffic-based canaries when:**
- Your service runs `1`–`5` replicas, where `1` canary pod would otherwise receive `20%`–`50%` of traffic.
- You require `1%`–`5%` progressive exposure, `0%` dark launches, or header-based canary routing for internal users.
- Clients hold long-lived HTTP/2 or gRPC connections that `kube-proxy` L4 balancing cannot redistribute mid-connection.

## Failure Modes

### Under-Provisioned Canary Pods (`setWeight` Without `setCanaryScale`)

On high-QPS services (`replicas: 20+`), jumping to `setWeight: 25` without `setCanaryScale` can overload the canary `ReplicaSet` if the controller only provisioned a minimal replica count. Always benchmark single-pod capacity and pair high initial weights with `setCanaryScale.replicas`.

### `dynamicStableScale: true` During an Outage

When `dynamicStableScale: true` is active at `setWeight: 50`, `stable` only has `50%` of its normal pods running. If you `abort` at `50%`, `100%` of traffic snaps back to `50%` of stable capacity while Kubernetes schedules and boots the remaining `50%`—potentially cascading into OOMKills or `503`s if the service is near saturation. Keep `dynamicStableScale: false` (the default) for latency-sensitive or high-utilization services.
