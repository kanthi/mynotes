---
title: Gradual Releases and Risk
---

# Gradual Releases and Risk

Adopting progressive delivery shifts failure from an all-or-nothing event into a bounded, measurable process, but gradual releases introduce their own failure modes. Long-lived canary windows, stateful schema changes, and noisy metrics can turn a safety mechanism into a source of outages if not engineered deliberately.

## Designing Safe Step Schedules

A canary step schedule balances **detection speed** against **statistical significance**. Advancing too fast misses slow-burning failures (memory leaks, connection pool exhaustion); advancing too slowly leaves two versions running in production longer than necessary, increasing operational complexity.

A practical baseline schedule for a tier-1 HTTP service:

```yaml
steps:
  - setWeight: 5
  - pause: { duration: 5m }   # Catch immediate crashes, 5xx spikes, and config errors
  - setWeight: 20
  - pause: { duration: 10m }  # Validate tail latency and downstream DB/cache pressure
  - setWeight: 50
  - pause: { duration: 15m }  # Verify autoscaling (HPA) and saturation under half load
```

### Statistical Significance at Low Traffic

At `setWeight: 5`, a service handling 20 requests per second sends only `1 RPS` to the canary `ReplicaSet`—60 requests per minute. A single transient network timeout yields a `1.6%` error rate for that minute, tripping a naive `1%` threshold.

Mitigate low-sample false aborts with three techniques:

1. **Minimum request floor**: Gate `failureCondition` on sufficient sample size (`sum(rate(http_requests_total[2m])) > 5`) so low-traffic periods evaluate as `Inconclusive` rather than `Failed`.
2. **Consecutive failure allowance**: Set `failureLimit: 2` or `3` in `AnalysisTemplate` so a single transient spike does not abort the entire release.
3. **Baseline comparison (Mann-Whitney / Kayenta-style)**: Compare the canary `ReplicaSet` against the live stable `ReplicaSet` in the same time window rather than against static thresholds, isolating release regressions from external traffic spikes or upstream outages.

## Stateful Dependencies and Schema Compatibility

Traffic splitting means **both the stable version ($v_1$) and the canary version ($v_2$) read and write the same databases, caches, and message queues simultaneously**. If $v_2$ breaks backward compatibility, aborting the canary will not repair corrupted state.

Enforce the **expand-and-contract** pattern across separate releases:

1. **Expand (Release 1)**: Add new nullable columns, dual-write to old and new formats, or introduce backward-compatible protobuf/JSON fields. Both $v_1$ and $v_2$ operate safely.
2. **Backfill**: Migrate existing rows asynchronously via a background job.
3. **Switch reads (Release 2)**: Canary $v_3$ reads from the new column/format while still tolerant of old data.
4. **Contract (Release 3)**: Drop legacy columns and dual-write code only after the rollback window for Release 2 has permanently closed.

> [!CAUTION]
> Never run destructive database migrations (`DROP COLUMN`, `ALTER TYPE`, incompatible cache key serialization) inside the same rollout that introduces application code depending on them. A canary abort leaves $v_1$ running against an incompatible schema.

## Session Affinity and Client Caching

Gradual traffic splitting assumes requests are stateless and independent. Two common architectures violate this assumption:

- **Stateful user sessions**: If a single user's browser hits $v_2$ on request 1 and $v_1$ on request 2, UI assets, CSRF tokens, or in-memory session state can break. Use header/cookie-based canary routing (`setCanaryScale` + `setHeaderRoute` or consistent hashing) for user-facing web apps during early canary stages.
- **Asset/bundle skew**: Single-page applications (SPAs) fetch `index.html` from $v_2$ and then request hashed JS chunks (`app.9f8a2.js`) that do not exist on $v_1$ pods. Serve static frontend assets from immutable object storage/CDN rather than from application pods, or enable sticky routing for asset paths.

## Operational Guardrails for Production Rollouts

Before enabling automated progressive delivery across a fleet, verify these four guardrails:

| Risk | Operational Guardrail |
| :--- | :--- |
| **Stuck rollouts blocking hotfixes** | Document emergency bypass (`kubectl argo rollouts abort` followed by reverting Git or pushing a fresh commit); Argo Rollouts starts a new canary immediately on spec change even if paused |
| **Monitoring backend outage** | Configure `inconclusiveLimit` in `AnalysisTemplate` so Prometheus downtime pauses the rollout for human review rather than blindly promoting or aborting |
| **HPA fighting canary scale** | Use `spec.strategy.canary.dynamicStableScale: true` or avoid scaling the canary `ReplicaSet` with a separate HPA during short canary windows |
| **Cascading retries masking errors** | Measure error rate at the ingress/mesh layer *before* client retries, or monitor retry rate alongside `5xx` rate |

```bash
# Inspect live rollout status, active ReplicaSets, and AnalysisRun results
kubectl argo rollouts get rollout checkout-api -n payments --watch

# Manually promote past a pause step or abort an unhealthy canary
kubectl argo rollouts promote checkout-api -n payments
kubectl argo rollouts abort checkout-api -n payments
```
