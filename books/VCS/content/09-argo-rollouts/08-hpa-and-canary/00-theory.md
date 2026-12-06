---
title: Theory
---

# Theory: HPA Owns Replicas; Canary Steps Also Own Replicas

Two independent Kubernetes control loops compete over pod count whenever you attach a `HorizontalPodAutoscaler` (`autoscaling/v2`) to an Argo `Rollout`. The HPA controller adjusts `Rollout.spec.replicas` based on CPU, memory, or custom metrics, while the Argo Rollouts controller splits capacity between the `stable` and `canary` `ReplicaSet`s according to the active canary step. Understanding where those two loops meet—and where they conflict—is essential to running autoscaled progressive delivery without capacity drops or skewed canary weights.

## The `/scale` Subresource Boundary

An HPA never reads or writes `ReplicaSet`s directly. Instead, it queries and patches the `/scale` subresource of its `scaleTargetRef`:

```yaml
scaleTargetRef:
  apiVersion: argoproj.io/v1alpha1
  kind: Rollout
  name: checkout-api
```

Argo Rollouts implements the `/scale` subresource on the `Rollout` CRD:

- **Read (`GET /scale`)**: Returns `status.HPAReplicas` (the total ready/current replicas across `stable` and `canary` managed by the Rollout) and `status.selector` (the label selector HPA uses to discover pods and scrape metrics from `metrics-server` or Prometheus Adapter).
- **Write (`PUT /scale`)**: Updates `Rollout.spec.replicas`.

Because `status.selector` matches **all** pods belonging to the `Rollout` (both `stable` and `canary`), the HPA computes average utilization across the combined fleet, then writes a single integer back to `Rollout.spec.replicas`.

## Two Canary Architectures Under HPA

How `Rollout.spec.replicas` translates into `stable` and `canary` pod counts depends on whether your Rollout uses a traffic router:

### 1. Replica-Based Canary (No Traffic Router)

Without a service mesh or ingress weight controller, traffic is distributed uniformly across all ready pods behind the Kubernetes `Service`. The only way to approximate `setWeight: W` is by adjusting the ratio of `canary` pods to `total` pods. Here, **both** HPA and `setWeight` directly determine pod counts, creating integer rounding distortion and blast-radius swings as HPA scales `Rollout.spec.replicas` up and down.

### 2. Traffic-Routed Canary (Istio, Gateway API, NGINX, ALB)

With a traffic router, `setWeight: W` controls the L7 proxy weight, **not** the pod ratio. By default, Argo Rollouts still scales the `canary` `ReplicaSet` proportionally to `setWeight` (so 10% weight gets ~10% of `spec.replicas` pods), **unless** you override it with `setCanaryScale`. In traffic-routed mode, HPA scaling `Rollout.spec.replicas` scales `stable` (and `canary` if `setCanaryScale.matchTrafficWeight` is true) without changing the L7 traffic split percentage.

## Control-Loop Collisions and Failure Modes

Even though `/scale` cleanly separates `HPA -> Rollout.spec.replicas` from `Rollout -> ReplicaSets`, four real-world failure modes emerge in production:

- **Signal dilution across mixed versions**: Because HPA averages CPU/memory across `status.selector` (both `stable` and `canary`), a canary with a 3x CPU regression at 10% traffic only raises fleet-wide CPU by ~20%. HPA either under-reacts (leaving canary pods CPU-throttled) or scales up *both* `stable` and `canary`, masking the regression until `AnalysisRun` catches it.
- **Scale-down stabilization vs. fast abort**: HPA's default `behavior.scaleDown.stabilizationWindowSeconds` is `300` seconds (5 minutes). During a canary surge or after an abort, HPA may hold `Rollout.spec.replicas` elevated for 5 minutes after load drops—or conversely, scale down `Rollout.spec.replicas` right as a canary step increases `setWeight`, starving `stable` capacity.
- **Startup lag overshoot**: When a new `canary` `ReplicaSet` spins up, pods take `initialDelaySeconds` + `readinessProbe` time before serving traffic. During that window, existing pods carry 100% of the load, causing HPA to observe high utilization and overshoot `spec.replicas`.
- **Single-pod minimum granularity**: HPA cannot scale a `Rollout` below `minReplicas`, and a canary step with `setWeight > 0` requires at least `1` canary pod. At small `minReplicas`, integer rounding breaks the intended percentage.

Next, [HPA with Replica-Based Canaries](01-hpa-problem.md) walks through the exact replica math and mitigations when no traffic router is present. For traffic-routed scaling controls, see [Metrics and Scaling](02-metrics-and-scaling.md) and [Controlling Canary Scale](03-setcanaryscale.md).
