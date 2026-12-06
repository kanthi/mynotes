---
title: Theory
---
# Theory: A Rollout Owns Stable and Canary ReplicaSets

A Kubernetes `Deployment` manages a single active transition between an old `ReplicaSet` and a new `ReplicaSet` using `RollingUpdate` or `Recreate`. A `Rollout` (`argoproj.io/v1alpha1`) replaces `Deployment` as the workload controller while keeping the same underlying primitive: it owns `apps/v1` `ReplicaSet` objects and delegates pod scheduling to them. The difference is that a `Rollout` tracks **two distinct roles** simultaneously—the `stable` `ReplicaSet` and the `canary` `ReplicaSet` (or `active` and `preview` in Blue-Green)—and advances between them through an explicit state machine.

## How the Controller Tracks Ownership

Every `ReplicaSet` created by a `Rollout` receives a deterministic hash label:

```text
rollouts-pod-template-hash: <10-char-alphanumeric-hash>
```

The Argo Rollouts controller computes this hash from `spec.template` (and injects it into the `ReplicaSet`'s `spec.selector.matchLabels` and `spec.template.metadata.labels`). Two fields in `Rollout.status` anchor the lifecycle:

| Status Field | Meaning |
| --- | --- |
| `status.stableRS` | Pod template hash of the known-good production `ReplicaSet` |
| `status.currentPodHash` | Pod template hash of the latest `spec.template` in the `Rollout` |
| `status.canary.weights` | Current traffic weight split (`canary` vs `stable`) reported by the controller |
| `status.phase` | Lifecycle state: `Healthy`, `Progressing`, `Paused`, or `Degraded` |

When `status.stableRS == status.currentPodHash` and all desired replicas are ready, the `Rollout` is `Healthy` and only the stable `ReplicaSet` holds running pods.

## State Machine Transitions

Updating `spec.template` (for example, changing the container image tag) changes `status.currentPodHash` while `status.stableRS` remains pinned to the previous revision. That divergence triggers the canary state machine:

```text
  spec.template changes
          │
          ▼
   [ Progressing ] ──► Creates canary ReplicaSet (new hash)
          │
          ▼
  Execute steps[i] ──► setWeight / setCanaryScale / analysis
          │
     ┌────┴────┐
     ▼         ▼
 [ Paused ]  Abort / Deadline Exceeded
     │         │
     │         ▼
     │    [ Degraded ] ──► Scale canary to 0, restore stable weight 100%
     ▼
  All steps complete ──► Promote canary hash to status.stableRS ──► [ Healthy ]
```

Unlike a `Deployment`, which scales the new `ReplicaSet` up and the old `ReplicaSet` down as fast as pod readiness allows, a `Rollout` stops at every `pause` or `analysis` step. During a pause, both `ReplicaSet`s remain scaled according to the current step, and `status.phase` stays `Paused` without timing out `progressDeadlineSeconds`.

> [!IMPORTANT]
> `progressDeadlineSeconds` (default `600`) only counts time spent in `Progressing` while waiting for pods to become ready or traffic weights to converge. Time spent in `Paused` does not consume the progress deadline.

## Service Selectors and Traffic Routing

How traffic reaches the `stable` and `canary` `ReplicaSet`s depends on whether a `TrafficRouter` (such as Gateway API `HTTPRoute`, Istio `VirtualService`, NGINX `Ingress`, or AWS ALB) is configured:

- **Replica-only mode (no `TrafficRouter`):** A single `Service` selects all pods matching `Rollout.spec.selector`. Both stable and canary pods sit behind the same `EndpointSlice`, so traffic percentage is approximated by the ratio of canary pods to total pods.
- **Traffic-router mode:** You declare `stableService` and `canaryService`. The controller patches each `Service`'s `spec.selector` with `rollouts-pod-template-hash: <hash>`, isolating stable pods from canary pods at the `EndpointSlice` level. The controller then instructs the `TrafficRouter` to split requests between `stableService` and `canaryService` by exact percentage.

## Common Failure Modes

- **Selector collision with a `Deployment`:** If an existing `Deployment` in the same namespace shares `spec.selector.matchLabels` with a `Rollout`, both controllers adopt or fight over the same pods. Always scale down or delete the `Deployment` (or use `workloadRef` migration) before activating the `Rollout` selector.
- **Stale `EndpointSlice` propagation on fast scale-down:** If a `ReplicaSet` is scaled to zero immediately upon promotion or abort, `kube-proxy` or Envoy endpoints may still route requests to terminating pods. Configure `scaleDownDelaySeconds` (default `30`) and `abortScaleDownDelaySeconds` (default `30`) so endpoints drain before pods terminate.
- **Excess `ReplicaSet` accumulation:** Setting `spec.revisionHistoryLimit` too high retains dozens of zero-replica `ReplicaSet`s in etcd, slowing informer caches in large clusters; keeping it between `3` and `5` preserves rollback history without bloating API list calls.

For the field-level comparison between native `Deployment`s and `Rollout`s, see [Rollout vs Deployment](01-rollout-vs-deployment.md).
