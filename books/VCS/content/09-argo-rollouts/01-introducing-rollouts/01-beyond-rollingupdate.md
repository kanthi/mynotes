---
title: Beyond RollingUpdate
---

# Beyond RollingUpdate

Kubernetes' built-in `Deployment` controller supports two strategies: `Recreate` and `RollingUpdate`. While `RollingUpdate` prevents planned downtime by replacing pods incrementally (`maxSurge` and `maxUnavailable`), it is a **pod-replacement mechanism**, not a progressive delivery engine. Understanding where `RollingUpdate` fails in production explains why controllers like Argo Rollouts exist.

## What `RollingUpdate` Actually Does

When you update a `Deployment`'s pod template, Kubernetes creates a new `ReplicaSet` and scales it up while scaling the old `ReplicaSet` down:

```yaml
# Standard Kubernetes Deployment RollingUpdate
apiVersion: apps/v1
kind: Deployment
metadata:
  name: checkout-api
spec:
  replicas: 10
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 2
      maxUnavailable: 1
```

This configuration ensures at least `9` pods are available at any moment and at most `12` pods exist during the transition. However, `RollingUpdate` has five structural limitations for high-stakes production services:

### 1. Traffic Proportion Is Tied to Pod Count

Kubernetes `Service` load-balancing distributes connections roughly equally across all `Ready` endpoints in an `EndpointSlice`. With `10` replicas, you cannot send `1%` or `5%` of traffic to the new version—the minimum granularity is $1 / (10 + 1) \approx 9\%$. For a 3-replica service, the first new pod immediately receives `25%` of all production traffic.

### 2. No Pause or Soak Windows

`RollingUpdate` advances as fast as `readinessProbe` succeeds. If `readinessProbe` passes in 5 seconds, a 10-pod `Deployment` finishes replacing every pod in under 30 seconds. There is no native way to pause at 10% traffic for 15 minutes to observe memory leaks, cache warm-up, or downstream database load.

### 3. `readinessProbe` Only Measures Local Process Health

Kubernetes considers a pod successful as soon as its `readinessProbe` returns `200 OK` (and `minReadySeconds` elapses). If the new version returns `500 Internal Server Error` on `/api/v1/checkout` due to a serialization bug, `readinessProbe` on `/healthz` keeps passing, and `RollingUpdate` happily replaces 100% of healthy pods with broken ones.

### 4. No Automated Rollback on Live Metrics

If an error spike occurs mid-rollout, `Deployment` has no integration with Prometheus, Datadog, or CloudWatch. Either `progressDeadlineSeconds` eventually expires (often 10 minutes later, and only if pods fail to become `Ready`), or an on-call engineer must manually run `kubectl rollout undo deployment/checkout-api`.

### 5. `kubectl rollout undo` Races with GitOps

In a GitOps workflow (such as Argo CD with `selfHeal: true`), running `kubectl rollout undo` creates drift against Git. Within seconds or minutes, Argo CD detects that the live `Deployment` image differs from Git and re-applies the broken version—unless you revert the commit in Git first.

> [!WARNING]
> Never rely on `kubectl rollout undo` as your primary rollback mechanism when Argo CD `selfHeal` is enabled. Either revert the Git commit or use a controller like Argo Rollouts that manages canary/stable `ReplicaSet` transitions within a single declarative `Rollout` spec.

## `Deployment` vs `Rollout` Side-by-Side

Argo Rollouts replaces `kind: Deployment` with `kind: Rollout` (`argoproj.io/v1alpha1`). The `spec.template`, `spec.replicas`, and `spec.selector` fields are identical to `Deployment`, making migration mechanical:

| Capability | Kubernetes `Deployment` (`RollingUpdate`) | Argo `Rollout` |
| :--- | :--- | :--- |
| **Pod management** | Creates & scales `ReplicaSet`s | Creates & scales `ReplicaSet`s (drop-in pod spec) |
| **Traffic granularity** | Coupled to replica ratio (`1 / N`) | Arbitrary L7 percentages (`1%`, `5%`, `20%`) via Gateway API / Istio / Ingress |
| **Pause & soak steps** | None (`minReadySeconds` only) | Timed pauses (`duration: 15m`) or indefinite manual gates |
| **Health evaluation** | `readinessProbe` only | Automated `AnalysisRun` queries (Prometheus, Datadog, Webhooks, Jobs) |
| **Rollback behavior** | Manual `rollout undo` (causes GitOps drift) | Automatic abort to stable `ReplicaSet` while keeping `Rollout` spec intact |
| **Preview / Blue-Green** | Requires maintaining two separate `Deployment`s | Built-in `activeService` and `previewService` switching |

## Migrating an Existing `Deployment` Safely

You can migrate a `Deployment` to an Argo `Rollout` without recreating pods from scratch by referencing the existing `Deployment` with `spec.workloadRef` (zero-downtime migration) or replacing the manifest directly:

```yaml
# Zero-downtime migration: Rollout adopts an existing Deployment's pod template
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: checkout-api
spec:
  replicas: 10
  workloadRef:
    apiVersion: apps/v1
    kind: Deployment
    name: checkout-api
  strategy:
    canary:
      steps:
        - setWeight: 10
        - pause: { duration: 5m }
        - setWeight: 50
        - pause: { duration: 10m }
```

Once the `Rollout` manages the `ReplicaSet`s, you scale the legacy `Deployment` to `0` and remove it, leaving Argo Rollouts in full control of progressive delivery.
