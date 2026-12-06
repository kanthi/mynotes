---
title: Success, Failure, Aborts
---

# Success, Failure, Aborts

An `AnalysisRun` does not merely fetch metrics; it runs a deterministic state machine that decides whether a `Rollout` advances, pauses, or aborts. Understanding how `successCondition`, `failureCondition`, limit counters, and abort delays interact prevents both silent bad releases and false-positive rollbacks.

## Measurement Evaluation and State Machine

Each metric in an `AnalysisTemplate` is evaluated on its configured `interval` (up to `count` times, or indefinitely if `count` is omitted). Every probe produces a single measurement record with a status: `Successful`, `Failed`, `Error`, or `Inconclusive`.

Argo Rollouts evaluates `successCondition` and `failureCondition` using the `expr` expression language against the `result` variable returned by the metric provider (for Prometheus, `result` is a slice of float64 values from an instant query, so `result[0]` is the scalar value).

The evaluation order for a single measurement is strict:

1. **Provider error**: If the provider fails (HTTP 500 from Prometheus, DNS failure, invalid PromQL, or query timeout), the measurement is recorded as `Error`, and `consecutiveError` increments.
2. **Failure check**: If `failureCondition` is defined and evaluates to `true`, the measurement is `Failed`.
3. **Success check**: If `successCondition` is defined and evaluates to `true`, the measurement is `Successful`.
4. **Fallback**:
   - If `successCondition` is defined and evaluates to `false` (and `failureCondition` did not match or was omitted), the measurement is `Failed`.
   - If neither condition matches—or if `successCondition` is omitted and `failureCondition` evaluates to `false`—the measurement is `Inconclusive`.

> [!IMPORTANT]
> When `successCondition` and `failureCondition` overlap (both evaluate to `true` for the same `result`), `failureCondition` wins because it is checked first. Always make your conditions mutually exclusive or rely on `successCondition` alone when a single threshold defines health.

### Threshold Limits and Metric-Level Rollup

A single transient spike should rarely abort a production rollout. Argo Rollouts aggregates individual measurements into a metric-level phase using four counters on each metric spec:

| Field | Default | Effect When Exceeded |
| :--- | :--- | :--- |
| `failureLimit` | `0` | Metric transitions to `Failed` when failed measurements `> failureLimit` |
| `inconclusiveLimit` | `0` | Metric transitions to `Inconclusive` when inconclusive measurements `> inconclusiveLimit` |
| `consecutiveErrorLimit` | `4` | Metric transitions to `Error` when consecutive errors `> consecutiveErrorLimit` |
| `dryRun` | `false` | Failures/errors are recorded on the `AnalysisRun` but do not fail the `Rollout` |

With the default `failureLimit: 0`, the **first** failed measurement (`1 > 0`) immediately marks the metric—and therefore the `AnalysisRun`—as `Failed`. Setting `failureLimit: 2` tolerates two bad intervals and aborts only on the third failure.

## Production AnalysisTemplate with Guarded Conditions

Prometheus instant queries return an empty vector `[]` when no time series match the label selector (for example, zero requests during a low-traffic window) or `NaN` when dividing `0 / 0`. In `expr`, indexing `result[0]` on an empty slice panics the expression evaluator and records a metric `Error`, eventually tripping `consecutiveErrorLimit`.

Guard every Prometheus condition against empty vectors and `NaN`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata:
  name: http-error-and-latency-gate
  namespace: payments
spec:
  args:
    - name: service-name
    - name: canary-hash
  metrics:
    - name: success-rate
      interval: 30s
      count: 10
      initialDelay: 30s
      failureLimit: 1
      inconclusiveLimit: 2
      consecutiveErrorLimit: 3
      successCondition: len(result) > 0 && !isNaN(result[0]) && result[0] >= 0.99
      failureCondition: len(result) > 0 && !isNaN(result[0]) && result[0] < 0.99
      provider:
        prometheus:
          address: http://prometheus-operated.monitoring.svc.cluster.local:9090
          query: |
            sum(rate(http_requests_total{
              service="{{args.service-name}}",
              rollouts_pod_template_hash="{{args.canary-hash}}",
              status!~"5.."
            }[2m]))
            /
            sum(rate(http_requests_total{
              service="{{args.service-name}}",
              rollouts_pod_template_hash="{{args.canary-hash}}"
            }[2m]))
```

Notice how `successCondition` and `failureCondition` interact here when `len(result) == 0` or `isNaN(result[0])`:
- Both `failureCondition` and `successCondition` evaluate to `false`.
- Because `successCondition` is present and returned `false`, Argo Rollouts marks the measurement `Failed` unless you handle empty/NaN explicitly!
- To treat zero-traffic `NaN` intervals as `Inconclusive` instead of `Failed`, omit `successCondition` and use only `failureCondition`, or invert the logic so `Inconclusive` is only triggered when `successCondition` is omitted. In practice, if you want zero-traffic intervals to count toward `inconclusiveLimit` rather than `failureLimit`, omit `successCondition` and define only `failureCondition`:

```yaml
      # Only fail when we actually have data and it breaches the SLO.
      # Empty or NaN results evaluate failureCondition to false -> Inconclusive.
      failureCondition: len(result) > 0 && !isNaN(result[0]) && result[0] < 0.99
      inconclusiveLimit: 3
```

> [!TIP]
> If your canary receives sparse traffic, pair `failureCondition`-only evaluation with `inconclusiveLimit: 3` and `initialDelay: 30s`. That way, cold pods or brief zero-traffic gaps register as `Inconclusive` rather than immediately aborting the rollout.

## What Happens on Abort

When an `AnalysisRun` transitions to `Failed`, `Error`, or `Inconclusive` (when `inconclusiveLimit` is exceeded), the Rollout controller triggers an automatic abort:

1. **Rollout phase**: `status.phase` becomes `Degraded` with condition `Progressing=False` (`Reason: RolloutAborted`).
2. **Traffic restoration**: If a traffic router (Istio, Gateway API, NGINX, ALB) is configured, the controller immediately resets the canary weight to `0` and routes 100% of traffic back to `stable`.
3. **Canary scale-down delay**: The canary `ReplicaSet` is **not** deleted or scaled to `0` immediately. By default, `spec.strategy.canary.abortScaleDownDelaySeconds` is `30` seconds. Keeping canary pods alive briefly gives log shippers, trace collectors, and engineers a window to inspect the failing pods before termination. Setting `abortScaleDownDelaySeconds: 0` scales the canary `ReplicaSet` to `0` immediately upon abort.
4. **History retention**: Failed `AnalysisRun` objects are retained up to `spec.strategy.canary.analysis.unsuccessfulRunHistoryLimit` (default `5`) or `spec.analysis.unsuccessfulRunHistoryLimit` so post-mortem inspection can read exact measurement values.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: checkout-api
  namespace: payments
spec:
  replicas: 6
  strategy:
    canary:
      abortScaleDownDelaySeconds: 60
      analysis:
        templates:
          - templateName: http-error-and-latency-gate
        args:
          - name: service-name
            value: checkout-api
          - name: canary-hash
            valueFrom:
              podTemplateHashValue: Canary
        dryRun:
          - metricName: success-rate
```

In the example above, `dryRun` lets you deploy a new `AnalysisTemplate` in shadow mode: the controller executes every PromQL query, evaluates `successCondition` / `failureCondition`, and records `DryRun` results in `AnalysisRun.status.metricResults`, but never aborts the `Rollout`.

## Inspecting Failures and Recovering from Aborts

Use the `kubectl argo rollouts` plugin to inspect the exact measurement that caused an abort:

```bash
# Watch rollout status and see which AnalysisRun failed
kubectl argo rollouts get rollout checkout-api -n payments

# Inspect the failing AnalysisRun measurements and conditions
kubectl argo rollouts get analysisrun -n payments \
  $(kubectl get analysisrun -n payments -l rollout=checkout-api --sort-by=.metadata.creationTimestamp -o jsonpath='{.items[-1].metadata.name}')
```

An aborted `Rollout` remains `Degraded` until you push a new pod template revision (fixing the bug) or explicitly undo/retry:

```bash
# Option 1: Undo back to the stable revision (clears Degraded once reconciled)
kubectl argo rollouts undo checkout-api -n payments

# Option 2: Retry the aborted revision (e.g., after fixing a broken Prometheus query)
kubectl argo rollouts retry rollout checkout-api -n payments
```

## Common Failure Modes

- **Division-by-zero `NaN` treated as `Failed`**: Writing `result[0] >= 0.99` in `successCondition` causes `NaN >= 0.99` to evaluate to `false`, which fails the measurement immediately when `failureLimit: 0`. Guard with `!isNaN(result[0])` or use `failureCondition` alone with `inconclusiveLimit`.
- **Prometheus unreachable during cluster maintenance**: If Prometheus restarts for 3 minutes and `interval: 30s` with default `consecutiveErrorLimit: 4`, the `AnalysisRun` enters `Error` after ~2 minutes and aborts a healthy rollout. Tune `consecutiveErrorLimit` to survive expected scrape/restart windows.
- **Unbounded measurement history bloat**: Long-running background analyses without `measurementRetention` store every measurement in the `AnalysisRun` custom resource, eventually hitting etcd's 1.5 MiB object size limit. Configure `measurementRetention` (e.g., `metricName` + `limit: 20`) on long-lived metrics.

For how to scope these checks to a single step versus the entire rollout lifecycle, see [Inline vs Background Analysis](03-inline-vs-background.md).
