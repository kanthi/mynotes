---
title: AnalysisTemplates and Experiments
---
# AnalysisTemplates and Experiments

Progressive delivery requires automated evidence before shifting more traffic. Argo Rollouts separates the **metric query definition** (`AnalysisTemplate` / `ClusterAnalysisTemplate`), the **immutable execution record** (`AnalysisRun`), and **ephemeral side-by-side workloads** (`Experiment`).

## AnalysisTemplate and ClusterAnalysisTemplate

An `AnalysisTemplate` is a reusable, parameterized blueprint describing which metrics to query and what constitutes success or failure. `ClusterAnalysisTemplate` is the cluster-scoped equivalent, useful for platform-wide SLO checks (such as HTTP 5xx error rate or p99 latency) shared across namespaces.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata:
  name: http-error-rate
  namespace: payments
spec:
  args:
    - name: service-name
  metrics:
    - name: success-rate
      interval: 30s
      count: 5
      initialDelay: 30s
      successCondition: result[0] >= 0.99
      failureLimit: 1
      inconclusiveLimit: 1
      provider:
        prometheus:
          address: http://prometheus-operated.monitoring.svc:9090
          query: |
            sum(rate(http_requests_total{service="{{args.service-name}}",status!~"5.."}[1m]))
            /
            sum(rate(http_requests_total{service="{{args.service-name}}"}[1m]))
```

Key metric fields control evaluation behavior:

- `initialDelay`: Waits before running the first measurement so newly started pods warm caches and accumulate scrape samples.
- `interval` and `count`: Polls every `30s` for `5` measurements (omitting `count` creates a continuous background analysis that runs until the rollout step or rollout completes).
- `successCondition`: A `gval` expression evaluated against the provider's `result`. Here `result[0]` is the scalar returned by Prometheus.
- `failureLimit`: Number of failed measurements allowed before the `AnalysisRun` transitions to `Failed` and aborts the `Rollout`.
- `inconclusiveLimit`: Number of `Inconclusive` measurements allowed before pausing the `Rollout` for human intervention.

## AnalysisRun Lifecycle

When a `Rollout` reaches an `analysis` step (or starts a `background` analysis), the controller instantiates an `AnalysisRun` with resolved `args` (such as `{{args.service-name}}`). The `AnalysisRun` is immutable once created and transitions through:

| Phase | Trigger | Effect on Rollout |
| --- | --- | --- |
| `Running` | Measurements in progress | Inline step blocks; background continues |
| `Successful` | `count` reached without exceeding limits | Advances to next step |
| `Failed` | `failureLimit` exceeded | Aborts rollout; traffic returns to 100% stable |
| `Error` | Provider unreachable or query syntax invalid (`consecutiveErrorLimit` exceeded) | Aborts rollout |
| `Inconclusive` | Neither `successCondition` nor `failureCondition` met, or `inconclusiveLimit` exceeded | Pauses rollout indefinitely |

> [!TIP]
> Use `dryRun` on new `metrics` entries during initial rollout onboarding. Dry-run measurements evaluate queries and record results in `AnalysisRun.status` without aborting production traffic on false positives.

## Experiments: Ephemeral Baseline vs Canary

An `AnalysisTemplate` queries existing `Rollout` pods. An `Experiment` (`argoproj.io/v1alpha1`) solves a different problem: it launches temporary `ReplicaSet`s for a bounded `duration`, optionally runs `analyses` against them, and deletes the temporary `ReplicaSet`s when finished.

Common use cases include:

- **Kayenta-style baseline comparison:** Running an identical replica count of the `stable` image (`baseline`) alongside the `canary` image (`canary`) on fresh pods so JVM warm-up, cache state, and pod age match.
- **Shadow or batch verification:** Running a candidate revision without attaching it to the production `Service`.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Experiment
metadata:
  name: checkout-baseline-vs-canary
  namespace: payments
spec:
  duration: 5m
  templates:
    - name: baseline
      replicas: 1
      selector:
        matchLabels:
          app: checkout-api
          role: baseline
      template:
        metadata:
          labels:
            app: checkout-api
            role: baseline
        spec:
          containers:
            - name: api
              image: ghcr.io/example/checkout-api:1.4.0
    - name: canary
      replicas: 1
      selector:
        matchLabels:
          app: checkout-api
          role: canary
      template:
        metadata:
          labels:
            app: checkout-api
            role: canary
        spec:
          containers:
            - name: api
              image: ghcr.io/example/checkout-api:1.5.0
```

When embedded inside a `Rollout` step, the `Rollout` automatically injects `templates` referencing `stable` and `canary` pod specs and cleans up the `Experiment` pods once `duration` expires.

## Common Failure Modes

- **Empty Prometheus vector (`NaN` or `[]`):** If no requests hit the canary service during the scrape window, `sum(rate(...)) / sum(rate(...))` divides `0 / 0` and returns `NaN`. Guard the expression in `successCondition` or PromQL (for example, `default(result[0], 1) >= 0.99` or checking `len(result) == 0`) so low-traffic periods do not falsely abort a rollout.
- **Wrong `namespace` for `AnalysisTemplate`:** A `Rollout` can only reference an `AnalysisTemplate` in the same namespace; cross-namespace templates must use `ClusterAnalysisTemplate` with `clusterScope: true`.
- **Missing `RBAC` for `Job` metrics:** When using `provider.job`, the Argo Rollouts controller service account needs permission to create and watch `batch/v1` `Job` resources in the target namespace.
