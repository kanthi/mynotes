---
title: Theory
---

# Theory: workloadRef Lets a Rollout Adopt a Deployment

Replacing a Kubernetes `Deployment` with an Argo `Rollout` is rarely a simple `sed` edit in production. Helm charts, Kustomize bases, and platform generators often emit `apps/v1 Deployment` manifests that application teams cannot fork, and deleting a live `Deployment` to recreate it as a `Rollout` drops all serving Pods unless orchestrated carefully. `spec.workloadRef` solves both problems by decoupling the **Pod template source** from the **ReplicaSet controller**.

## Two Migration Paths

| Dimension | Direct Conversion | `workloadRef` Adoption |
| :--- | :--- | :--- |
| Manifest change | Replace `kind: Deployment` with `kind: Rollout` | Keep `Deployment`, add `Rollout` pointing to it |
| Third-party Helm charts | Requires forking templates or post-renderers | Works unmodified with upstream charts |
| Zero-downtime cutover | Requires multi-step scale or orphan dance | Built-in via `scaleDown: onsuccess` or `progressively` |
| GitOps drift risk | None once `Deployment` is deleted | Requires ignoring `Deployment.spec.replicas` |

## How `workloadRef` Works in the Controller

When a `Rollout` specifies `spec.workloadRef` instead of an inline `spec.template`:

1. **Template resolution:** The Argo Rollouts controller watches the referenced `Deployment` (`apiVersion: apps/v1`, `kind: Deployment`, `name: <target>`). On each reconciliation, it reads `deployment.spec.template` and copies it into memory as the desired Pod template for the Rollout's `ReplicaSet`.
2. **Ownership separation:** The `Rollout` creates and owns its own `ReplicaSet` objects (`ownerReferences` point to the `Rollout`, not the `Deployment`). A `Deployment` controller and a `Rollout` controller never share ownership of the same `ReplicaSet`.
3. **Selector continuity:** Because the `Rollout` uses the same Pod labels as the `Deployment` (or adds `rollouts-pod-template-hash` while preserving app labels), the existing Kubernetes `Service` routes traffic seamlessly across both the old `Deployment` Pods and the new `Rollout` Pods during cutover.

> [!IMPORTANT]
> When `spec.workloadRef` is set, the `Rollout` must omit `spec.template` and `spec.selector` (or leave them unset so the controller derives them from the referenced `Deployment`). Defining both `workloadRef` and `spec.template` is rejected by CRD validation.

## Capacity Handoff: `scaleDown` Modes

Once a `Rollout` adopts a `Deployment`, both controllers would otherwise maintain `spec.replicas` Pods, doubling cluster footprint and bypassing connection limits. The `scaleDown` field on `workloadRef` controls when the Rollouts controller patches `deployment.spec.replicas` to `0`:

- **`onsuccess` (default for safe cutovers):** The `Deployment` stays at full replica count while the `Rollout` brings up its initial `ReplicaSet` and passes readiness checks. Only after the `Rollout` reaches `Healthy` does the controller scale the `Deployment` to `0`. Peak capacity temporarily reaches `2x` replicas during the first migration.
- **`progressively`:** As the `Rollout` scales its `ReplicaSet` up (for example, `25% -> 50% -> 100%`), the controller scales the `Deployment` down proportionally (`75% -> 50% -> 0%`). Total Pod count stays bounded near `1x` replicas, which is essential for memory-constrained clusters or database connection pools.
- **`never`:** The Rollouts controller reads `deployment.spec.template` but never mutates `deployment.spec.replicas`. Use this only when an external controller manages scaling or during read-only shadow validation.

## GitOps and Controller Contention

Scaling the `Deployment` to `0` from inside the cluster introduces a classic GitOps conflict: Git still declares `replicas: 3` on the `Deployment`, while the Rollouts controller patches `replicas: 0` in etcd. Without an `ignoreDifferences` rule in Argo CD (or equivalent drift exclusion), `selfHeal: true` immediately scales the `Deployment` back up to `3`, causing a continuous scale-up/scale-down loop.

Similarly, a `HorizontalPodAutoscaler` targeting the `Deployment` will fight `scaleDown` until its `scaleTargetRef` is repointed to the `Rollout`. Understanding this ownership boundary—who owns `spec.template` (Git/Helm via `Deployment`) versus who owns `spec.replicas` and `ReplicaSet` lifecycle (`Rollout` + `HPA`)—is the foundation for clean migrations.
