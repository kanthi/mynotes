---
title: Inline vs Background Analysis
---

# Inline vs Background Analysis

Argo Rollouts supports two distinct scopes for running an `AnalysisTemplate` during a canary release: **inline** (scoped to a single step in `steps[]`) and **background** (scoped to the `Rollout` across all subsequent steps). Choosing the wrong scope either deadlocks the release pipeline or leaves high-traffic phases unmonitored.

## Execution Scope Comparison

| Dimension | Inline Analysis (`steps[].analysis`) | Background Analysis (`canary.analysis`) |
| :--- | :--- | :--- |
| **Where defined** | Inside `spec.strategy.canary.steps[]` | Directly under `spec.strategy.canary.analysis` |
| **Execution model** | Synchronous gate; blocks next step until terminal | Asynchronous; runs concurrently with steps |
| **Start trigger** | When the step index is reached | When `startingStep` (default `0`) is reached |
| **Completion** | Must finish (`count` required) to advance | Terminates automatically when rollout promotes or aborts |
| **Typical `count`** | Bounded (e.g., `count: 5`, `interval: 1m`) | Omitted (runs continuously until rollout ends) |
| **Primary use case** | Smoke tests, load-gen jobs, step-specific soak gates | Continuous SLO guardrails (5xx rate, p99 latency, OOMs) |

## Inline Analysis: Synchronous Step Gates

An inline analysis runs as an explicit step in `spec.strategy.canary.steps`. The Rollout controller pauses progression at that step, creates an `AnalysisRun`, and waits until the `AnalysisRun` reaches `Successful`.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: search-service
  namespace: storefront
spec:
  replicas: 4
  strategy:
    canary:
      steps:
        - setWeight: 10
        - pause: { duration: 1m }
        - analysis:
            templates:
              - templateName: canary-smoke-and-latency
            args:
              - name: canary-hash
                valueFrom:
                  podTemplateHashValue: Canary
        - setWeight: 50
        - pause: { duration: 5m }
        - setWeight: 100
```

Because inline analysis blocks progression, the referenced `AnalysisTemplate` **must** be bounded—either by `count` on every metric or by a finite provider such as a Kubernetes `Job`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata:
  name: canary-smoke-and-latency
  namespace: storefront
spec:
  args:
    - name: canary-hash
  metrics:
    - name: p99-latency-ms
      interval: 30s
      count: 4
      failureLimit: 1
      successCondition: len(result) > 0 && !isNaN(result[0]) && result[0] < 250
      provider:
        prometheus:
          address: http://prometheus-operated.monitoring.svc.cluster.local:9090
          query: |
            histogram_quantile(0.99,
              sum(rate(http_request_duration_seconds_bucket{
                rollouts_pod_template_hash="{{args.canary-hash}}"
              }[1m])) by (le)
            ) * 1000
```

Here, the step takes `4 * 30s = 2 minutes` to complete. Once all 4 measurements pass, the `AnalysisRun` becomes `Successful` and the Rollout advances to `setWeight: 50`.

> [!CAUTION]
> Never reference an `AnalysisTemplate` that omits `count` inside `steps[].analysis`. Without `count` (or a terminating `Job`), the `AnalysisRun` stays `Running` forever and the Rollout never advances past that step.

## Background Analysis: Continuous Guardrails

Background analysis starts at `startingStep` and runs continuously in parallel with `setWeight`, `pause`, and even other inline `analysis` steps. If the background `AnalysisRun` fails at any point—for example, when traffic scales from 10% to 50% and triggers a connection-pool exhaustion—the Rollout aborts immediately without waiting for the current `pause` duration to expire.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: search-service
  namespace: storefront
spec:
  replicas: 4
  strategy:
    canary:
      analysis:
        startingStep: 1
        templates:
          - templateName: continuous-5xx-guardrail
        args:
          - name: stable-hash
            valueFrom:
              podTemplateHashValue: Stable
          - name: canary-hash
            valueFrom:
              podTemplateHashValue: Canary
      steps:
        - setWeight: 5
        - pause: { duration: 2m }   # Step 1: background analysis starts here
        - setWeight: 25
        - pause: { duration: 10m }
        - setWeight: 50
        - pause: { duration: 10m }
```

Setting `startingStep: 1` skips the initial `setWeight: 5` transition while Envoy/Gateway routes propagate and pods warm up, then monitors continuously from the first `pause` onward.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata:
  name: continuous-5xx-guardrail
  namespace: storefront
spec:
  args:
    - name: stable-hash
    - name: canary-hash
  metrics:
    - name: canary-vs-stable-5xx-ratio
      interval: 30s
      # No 'count': runs until the Rollout promotes or aborts
      failureLimit: 2
      inconclusiveLimit: 4
      failureCondition: len(result) > 0 && !isNaN(result[0]) && result[0] > 0.02
      provider:
        prometheus:
          address: http://prometheus-operated.monitoring.svc.cluster.local:9090
          query: |
            (
              sum(rate(http_requests_total{rollouts_pod_template_hash="{{args.canary-hash}}",status=~"5.."}[2m]))
              /
              clamp_min(sum(rate(http_requests_total{rollouts_pod_template_hash="{{args.canary-hash}}"}[2m])), 1)
            )
            -
            (
              sum(rate(http_requests_total{rollouts_pod_template_hash="{{args.stable-hash}}",status=~"5.."}[2m]))
              /
              clamp_min(sum(rate(http_requests_total{rollouts_pod_template_hash="{{args.stable-hash}}"}[2m])), 1)
            )
```

Notice `clamp_min(..., 1)` in the denominator: it prevents `0 / 0` `NaN`s when the canary has zero requests while still reporting the true error-rate delta once traffic exceeds 1 req/s.

## Combining Inline and Background Analysis

Production rollouts commonly pair both mechanisms:

1. **Background analysis** watches invariants that must hold at every traffic level (5xx error rate, container restarts, memory saturation).
2. **Inline analysis** runs deterministic gates at specific milestones (a synthetic k6/Job smoke test at 5% weight, or a strict latency check before jumping from 25% to 50%).

Verify both `AnalysisRun` objects simultaneously with `kubectl`:

```bash
kubectl get analysisrun -n storefront -l rollout=search-service \
  -o custom-columns=NAME:.metadata.name,PHASE:.status.phase,STARTED:.metadata.creationTimestamp
```

## Common Failure Modes

- **Premature `startingStep: 0` false aborts**: Starting background analysis at step `0` evaluates metrics before the canary `ReplicaSet` is ready or before the first Prometheus scrape completes (`15s`–`30s`). Always set `startingStep` after the first `setWeight` + `pause` (or add `initialDelay` on the metric).
- **Manual promotion while background analysis is `Running`**: Running `kubectl argo rollouts promote` skips remaining `pause` steps and promotes the canary to 100%, which terminates the background `AnalysisRun` as `Successful` (cancelled by controller). It does **not** wait for another measurement cycle, so inspect metrics before manually promoting.
- **Inline analysis reused as background**: An inline `AnalysisTemplate` with `count: 4` and `interval: 30s` finishes in 2 minutes even if placed in `canary.analysis`. Once it reaches `Successful`, the rest of the rollout has **no** background protection. Keep separate templates (or omit `count` for background templates).

Next, review [Success, Failure, Aborts](02-success-failure-aborts.md) for the exact evaluation rules governing each measurement.
