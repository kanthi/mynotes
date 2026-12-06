---
title: Theory
---

# Theory: Blue-Green is Two Stacks and One Cutover

A Blue-Green deployment runs two complete `ReplicaSet` stacks side by side—the **active** stack serving production traffic and the **preview** stack running the new revision—and switches all production traffic in a single atomic selector update. Unlike a canary rollout, which splits live user traffic incrementally across overlapping versions, Blue-Green isolates the new revision behind a dedicated preview endpoint until validation passes, then cuts over 100% of production traffic at once.

## How Argo Rollouts Implements the Cutover

Kubernetes `Service` objects route traffic to pods matching `spec.selector`. In a standard `Deployment`, every `ReplicaSet` shares the same selector labels, so a `Service` sends traffic to both old and new pods simultaneously during a `RollingUpdate`.

Argo Rollouts breaks that coupling by injecting a unique `rollouts-pod-template-hash` label into every `ReplicaSet` pod template it creates and managing the `spec.selector` of two separate `Service` objects:

```text
                        ┌───────────────────────────────┐
  Production Traffic ──►│ activeService                 │
                        │ selector: hash=blue-7d9f      │──► Blue ReplicaSet (v1, 100% live)
                        └───────────────────────────────┘

                        ┌───────────────────────────────┐
  QA / Smoke Tests  ───►│ previewService                │
                        │ selector: hash=green-4c2a     │──► Green ReplicaSet (v2, 0% live)
                        └───────────────────────────────┘
```

When you update the container image on the `Rollout`:

1. **Provision**: Argo Rollouts creates the Green `ReplicaSet` and waits for its pods to pass readiness probes.
2. **Preview bind**: The controller patches `previewService.spec.selector["rollouts-pod-template-hash"]` to match the Green `ReplicaSet`. Production traffic on `activeService` remains untouched on Blue.
3. **Pre-promotion gate**: Optional `prePromotionAnalysis` runs against the preview stack, followed by either a manual pause (`autoPromotionEnabled: false`) or an automatic timer (`autoPromotionSeconds`).
4. **Atomic cutover**: On promotion, the controller patches `activeService.spec.selector["rollouts-pod-template-hash"]` to the Green hash. `kube-proxy` (or your CNI/service mesh) updates endpoints across cluster nodes.
5. **Warm retention and scale-down**: The Blue `ReplicaSet` stays running for `scaleDownDelaySeconds` so a rollback only requires flipping `activeService` back to the Blue hash, after which Blue scales to zero.

## When Blue-Green Beats Canary

Blue-Green and Canary solve different operational constraints. Choosing between them depends on version compatibility, cluster capacity, and validation requirements:

| Dimension | Blue-Green | Canary |
| --- | --- | --- |
| Live version skew | Zero skew after cutover; only one version serves production at a time | Both versions serve production simultaneously during rollout |
| Peak resource overhead | Up to 200% of steady-state CPU/memory during transition | Configurable (often 105%–125% with `dynamicStableScale` or small steps) |
| Blast radius on cutover | 100% of production traffic hits the new stack at once | Bounded to the active `setWeight` (for example, 5% or 10%) |
| Pre-cutover validation | Full-stack smoke tests, synthetic suites, and manual QA via `previewService` | Real production traffic on a small slice (or header-routed synthetic traffic) |
| Rollback speed | Instantaneous while `scaleDownDelaySeconds` has not expired | Instantaneous if stable pods are kept warm (`dynamicStableScale: false`) |

Blue-Green is the stronger choice when:

- **Mixed-version traffic breaks clients**: Single-page applications with hashed asset bundles, stateful WebSocket protocols, or APIs that cannot tolerate requests bouncing between `v1` and `v2` backends.
- **Compliance requires pre-production sign-off**: Regulated workloads where an isolated preview environment must pass automated integration tests or human approval before a single production request reaches the new binary.
- **Traffic is too low for statistical canary analysis**: Services receiving a handful of requests per minute cannot generate meaningful error-rate signals at 5% weight, making synthetic testing against `previewService` more reliable.

## Architectural Tradeoffs and Failure Boundaries

Because Blue-Green switches 100% of traffic in one step, two failure boundaries dominate production operations:

1. **Capacity doubling**: A cluster running near 60% utilization cannot schedule a second full-sized `ReplicaSet` unless Cluster Autoscaler or Karpenter provisions nodes in time. Using `previewReplicaCount` reduces the preview footprint during testing, but Argo Rollouts must still scale the preview `ReplicaSet` up to `spec.replicas` before completing promotion.
2. **Long-lived connection inertia**: Patching `activeService.spec.selector` updates Kubernetes `Endpoints`/`EndpointSlice` objects for *new* connections. Existing persistent TCP, gRPC, or HTTP/2 keep-alive connections remain bound to Blue pods until those connections close or Blue pods terminate after `scaleDownDelaySeconds`.

> [!IMPORTANT]
> Blue-Green does not protect against database schema incompatibility by itself. Because the Blue stack remains warm during `scaleDownDelaySeconds` for instant rollback, any schema migration run before cutover must remain backward-compatible with Blue until `scaleDownDelaySeconds` expires.

To configure the two `Service` objects and inspect how Argo Rollouts mutates their selectors, continue to [Active and Preview Services](01-active-and-preview.md).
