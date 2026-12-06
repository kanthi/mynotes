---
title: Theory
---

# Theory: Analysis is a Predicate on Metrics Over a Window

Manual `pause` steps shift the burden of verification onto an engineer watching dashboards. Automated canary analysis replaces subjective dashboard checks with a deterministic predicate evaluated by the Argo Rollouts controller over a sliding time window.

An analysis does not inspect raw logs or trace spans directly; it queries a metric backend on a fixed cadence, applies a boolean expression to each sample, and decides whether the release is healthy, degraded, or inconclusive.

## Anatomy of a Metric Predicate

Every automated metric check in Argo Rollouts consists of four parts:

1. **Provider**: The backend queried for telemetry—most commonly `prometheus` (PromQL), though `datadog`, `newRelic`, `cloudWatch`, `graphite`, `influxdb`, `kayenta`, `wavefront`, `web` (HTTP JSON webhook), and Kubernetes `job` providers are also supported.
2. **Query and Window**: A time-bounded aggregation, such as a 2-minute rate of HTTP `5xx` responses (`sum(rate(istio_requests_total{response_code=~"5.."}[2m])) / sum(rate(istio_requests_total[2m]))`).
3. **Success and Failure Conditions**: Expressions evaluated against the query result (`result[0]` for a scalar or single-element vector). For example, `result[0] <= 0.01` requires an error rate at or below `1%`.
4. **Sampling Policy**: `interval` (how often to query), `count` (total measurements before finishing, or omitted for continuous background runs), `failureLimit` (how many failed measurements trigger `Failed`), `inconclusiveLimit`, and `consecutiveErrorLimit`.

## Outcome States: Successful, Failed, Inconclusive, Error

Argo Rollouts distinguishes four measurement outcomes, and confusing them leads to fragile release gates:

| Outcome | Trigger | Effect on `Rollout` |
| :--- | :--- | :--- |
| **`Successful`** | `successCondition` evaluates to `true` (and `failureCondition` is `false` or unset) for the required `count`. | Inline analysis advances to the next step; background analysis keeps running until rollout completes. |
| **`Failed`** | `failureCondition` evaluates to `true` (or `successCondition` is `false` when `failureCondition` is omitted) more than `failureLimit` times. | **Aborts the `Rollout`** immediately, shifting `100%` traffic back to `stable`. |
| **`Inconclusive`** | Neither `successCondition` nor `failureCondition` evaluates to `true` (when both are defined), exceeding `inconclusiveLimit`. | **Pauses the `Rollout`** for human intervention instead of auto-aborting. |
| **`Error`** | The provider query fails (network timeout, TLS error, PromQL syntax error) more than `consecutiveErrorLimit` times (default `4`). | Terminates the `AnalysisRun` in `Error` and **aborts the `Rollout`**. |

> [!IMPORTANT]
> If you define **only** `successCondition` (and omit `failureCondition`), any measurement where `successCondition` is `false` counts as a failure toward `failureLimit`. Define both `successCondition` and `failureCondition` when you want a middle band to pause (`Inconclusive`) rather than auto-abort.

## Time-Window Alignment and PromQL Pitfalls

### Empty Series and Division by Zero

During low-traffic periods (nights, staging clusters, or `1%` canaries), a PromQL ratio like:

```promql
sum(rate(http_requests_total{status=~"5.."}[2m]))
/
sum(rate(http_requests_total[2m]))
```

returns **empty** (`[]`, or `NaN` if numerator and denominator resolve strangely) when zero requests arrive in the `[2m]` window. In Argo Rollouts, evaluating `result[0] <= 0.01` on an empty slice `[]` raises an index-out-of-bounds **evaluation error**, which increments `consecutiveErrorLimit` and aborts a healthy canary!

Two defensive patterns prevent this:

1. **In PromQL**, append `or vector(0)` (or guard the denominator with `> 0`) so idle periods return `0` instead of an empty vector:
   ```promql
   (
     sum(rate(http_requests_total{status=~"5.."}[2m]))
     /
     (sum(rate(http_requests_total[2m])) > 0)
   ) or vector(0)
   ```
2. **In the condition expression**, wrap `result[0]` with `default(result[0], 0)` (or `len(result) == 0 || result[0] <= 0.01`) so missing data defaults safely.

### Scrape Interval vs Analysis `interval`

If Prometheus scrapes your pods every `30s`, querying `rate(...[30s])` every `10s` produces jittery spikes and repeated identical samples. As a rule of thumb:
- Set the PromQL range vector (`[2m]` or `[5m]`) to at least **4× the Prometheus scrape interval** so every window contains multiple data points.
- Set `initialDelay` (e.g., `60s`) on the metric so the canary pods have time to receive traffic and be scraped at least twice before the first measurement runs.
- Set `failureLimit: 2` or `3` rather than `0` so a single transient network blip does not abort a healthy release.
