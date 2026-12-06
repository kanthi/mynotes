---
title: Theory
---
# Theory: The Lab is a Tiny Cluster that Still Reconciles from Git

Testing progressive delivery solely with imperative `kubectl apply` and `kubectl set image` hides the most important production boundary: **GitOps reconciliation**. A `Rollout` lives inside an ecosystem where Git owns the desired `spec.template`, the Argo Rollouts controller owns `ReplicaSet`s and `status`, and a traffic router owns live request weights.

## Separation of Ownership

In a GitOps-managed cluster (such as Argo CD + Argo Rollouts), three actors mutate Kubernetes objects without stepping on each other:

| Actor | Owns | Never Mutates Directly |
| --- | --- | --- |
| Git repository + Argo CD | `Rollout.spec.template`, `Rollout.spec.strategy`, `AnalysisTemplate` | `ReplicaSet`s, `AnalysisRun`s, `Service` hash selectors |
| Argo Rollouts controller | `ReplicaSet`s, `AnalysisRun`s, `Experiment`s, `Service` `rollouts-pod-template-hash` | `Rollout.spec.template` |
| Operator / CI (`kubectl argo rollouts`) | Pause/promote/abort state (`status.pauseConditions`, `status.abort`) | `Rollout.spec.template` in a GitOps-managed app |

When you push a new image tag to Git, Argo CD syncs `Rollout.spec.template` to the cluster. Argo CD sees the `Rollout` transition from `Healthy` to `Progressing` and then `Suspended` (when `status.phase == Paused`). Crucially, promoting or aborting that canary with `kubectl argo rollouts promote` or `abort` does **not** make the Argo CD `Application` `OutOfSync`, because promotion clears `pauseConditions` in `status` rather than rewriting `spec.template`.

```text
  Git commit (new image)
          │
          ▼
  Argo CD syncs Rollout.spec.template
          │
          ▼
  Rollouts controller ──► Creates canary RS ──► Pauses at step[i]
          │                                          │
          │                                   Argo CD: Suspended
          ▼
  Operator runs: kubectl argo rollouts promote
          │
          ▼
  Rollouts controller completes steps ──► Argo CD: Healthy
```

## Why Local Labs Must Preserve This Boundary

If a local lab omits an ingress/gateway data plane or skips GitOps sync rules:

- **Weight steps lie without a router:** Without a `TrafficRouter` (such as Gateway API, NGINX Ingress, or Istio), a 1-replica or 2-replica lab `Rollout` rounds `setWeight: 10` to `0` or `1` pod—either `0%` or `50%` traffic.
- **Imperative `set image` masks drift:** Running `kubectl argo rollouts set image` in an Argo CD-managed namespace triggers immediate `OutOfSync` drift (and if `selfHeal: true` is enabled, Argo CD reverts your test image seconds later).
- **Resource starvation breaks readiness:** A `Rollout` with `maxSurge: 1` temporarily runs `replicas + 1` pods plus any `Experiment` or `Prometheus` pods. Setting realistic, small `requests` in the lab ensures canary pods schedule immediately on a single-node `kind` cluster instead of stalling in `Pending`.

> [!NOTE]
> Even when testing manually without Argo CD during early experiments, structure your lab manifests in a clean Git directory and apply them declaratively (`kubectl apply -k` or `kubectl apply -f`). That keeps every experiment reproducible and ready for GitOps automation.

## Failure Modes in Local Rollout Labs

- **Argo CD `selfHeal` fighting `Service` selectors:** If Argo CD compares `Service.spec.selector` strictly and `selfHeal: true` is enabled, it may strip `rollouts-pod-template-hash` injected by Argo Rollouts. Always add `ignoreDifferences` for `Service` selectors or disable `selfHeal` on unmanaged selector keys.
- **Missing metrics scrape target:** Testing `AnalysisTemplate`s without a running Prometheus scraping the canary pods causes `AnalysisRun`s to fail with `Error` (connection refused) or `Inconclusive` (empty vector) before traffic behavior is ever tested.

With the architectural boundaries clear, build the local cluster and controller stack in [Rollouts Lab Stack](01-lab-stack.md).
