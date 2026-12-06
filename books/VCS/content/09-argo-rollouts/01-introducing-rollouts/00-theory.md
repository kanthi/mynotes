---
title: Theory
---

# Theory: Progressive Delivery is Reducing Blast Radius Over Time

Every software release carries non-zero failure probability. Even after passing unit tests, integration suites, and staging checks, production introduces real traffic distributions, unseen data shapes, cold caches, and hardware-level timing. **Progressive delivery** treats deployment as a controlled experiment: expose a new version to a small, bounded fraction of traffic, measure real-time health signals, and either expand exposure or abort automatically before the majority of users are affected.

## Quantifying Blast Radius

In an all-at-once deployment (or an unpaused Kubernetes `RollingUpdate`), 100% of users experience a bad release within seconds to minutes. Define **blast radius** $B$ as the fraction of requests (or users) impacted during the window between release start and failure detection plus rollback:

$$B = f(w) \times \frac{T_{\text{detect}} + T_{\text{rollback}}}{T_{\text{window}}}$$

where $f(w)$ is the traffic weight routed to the candidate version. Progressive delivery minimizes $B$ along two independent axes:

1. **Spatial bounding ($f(w)$)**: Restrict initial exposure to 1%–5% of traffic, internal dogfood headers, or a single canary cell rather than 100% of production.
2. **Temporal bounding ($T_{\text{detect}} + T_{\text{rollback}}$)**: Replace human-in-the-loop log inspection with continuous automated metric evaluation (`AnalysisRun`) and sub-second traffic shifting on failure.

```text
Traffic to v2
100% |                                              +------- (Full Promotion)
     |                                    +---------+
 50% |                          +---------+
     |                +---------+
 10% |      +---------+
  5% |  +---+
  0% +--+-----------------------------------------------------> Time
        ^   ^         ^         ^         ^
      Step  Analysis  Analysis  Analysis  Abort -> 0% immediately
```

## Decoupling Deployment from Release

Traditional Kubernetes `Deployment` objects couple **deployment** (starting pods with a new container image) with **release** (serving production traffic to those pods). As soon as a new `Deployment` pod passes its `readinessProbe`, Kubernetes adds its IP to the `Service`'s `EndpointSlice`, and `kube-proxy` begins sending it an equal share of live traffic.

Progressive delivery separates these two lifecycle phases:

- **Deployment**: Bring up candidate `ReplicaSet` pods, warm caches, run init containers, and verify `readinessProbe` without exposing them to live user traffic (or exposing them only to synthetic/preview traffic).
- **Release**: Adjust L7 routing weights (Gateway API `HTTPRoute`, Istio `VirtualService`, Envoy, NGINX Ingress) or `Service` selectors in discrete, observable steps gated by health metrics.

> [!IMPORTANT]
> Decoupling deployment from release means a crash-looping or slow-starting pod never receives production traffic, and a subtle logic bug (such as an HTTP 500 on a specific checkout path) is caught at 5% traffic rather than 100%.

## The Feedback Loop: Metrics as Control Signals

A progressive rollout is only as reliable as the signals governing promotion. Relying solely on Kubernetes pod `Ready` status only proves that `/healthz` returned `200 OK`—it cannot detect elevated p99 latency, database connection pool exhaustion, business-metric drops, or silent 4xx/5xx regressions.

An automated progressive delivery controller closes the loop using **Service Level Indicators (SLIs)**:

- **Error rate**: Ratio of `5xx` responses to total requests (`rate(http_requests_total{status=~"5.."}[2m]) / rate(http_requests_total[2m])`).
- **Tail latency**: `histogram_quantile(0.99, ...)` compared against an absolute SLO threshold or baseline canary-vs-stable comparison.
- **Saturation & resource health**: Memory growth rate, CPU throttling, or queue depth.
- **Domain metrics**: Checkout conversion rate, payment authorization success rate, or message processing lag.

When any metric breaches its `failureCondition` during a step, the controller immediately shifts traffic weight back to `0%` on the candidate `ReplicaSet`, marks the rollout `Degraded`, and preserves the failed pods (or scales them down after a cooldown) for post-mortem inspection.
