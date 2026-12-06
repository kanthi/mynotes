---
title: Canary and Blue-Green Progressive Delivery
---

# Canary and Blue-Green Progressive Delivery

Argo Rollouts implements two primary progressive delivery strategies—**Canary** and **Blue-Green**—through a single `Rollout` custom resource. Both strategies manage underlying `ReplicaSet`s, coordinate traffic routing with Ingress controllers, Service Meshes, or Kubernetes Gateway API, and gate progression on automated `AnalysisRun` evaluations.

![Argo Rollouts canary traffic splitting with automated Prometheus AnalysisRun promotion or abort](../../../images/diagram-vcs-argo-rollouts-canary.svg)

## Canary Strategy Architecture

In a canary release, Argo Rollouts brings up a new `ReplicaSet` alongside the stable `ReplicaSet` and executes `spec.strategy.canary.steps` sequentially. Each step can adjust traffic weight (`setWeight`), pause for a fixed duration or manual approval (`pause`), trigger an `AnalysisRun` (`analysis`), or execute an experiment.

```yaml
# Production Canary Rollout with Gateway API traffic splitting and Prometheus Analysis
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: checkout-api
  namespace: payments
spec:
  replicas: 6
  revisionHistoryLimit: 3
  selector:
    matchLabels:
      app: checkout-api
  template:
    metadata:
      labels:
        app: checkout-api
    spec:
      containers:
        - name: api
          image: ghcr.io/acme/checkout-api:v3.2.0
          ports:
            - containerPort: 8080
  strategy:
    canary:
      canaryService: checkout-api-canary
      stableService: checkout-api-stable
      trafficRouting:
        plugins:
          argoproj-labs/gatewayAPI:
            httpRoute: checkout-api-route
            namespace: payments
      analysis:
        templates:
          - templateName: http-slo-check
        startingStep: 1
        args:
          - name: service-name
            value: checkout-api-canary.payments.svc.cluster.local
      steps:
        - setWeight: 5
        - pause: { duration: 5m }
        - setWeight: 25
        - pause: { duration: 10m }
        - setWeight: 50
        - pause: { duration: 15m }
```

### Automated Promotion and Abort with `AnalysisTemplate`

When `analysis` is attached to the canary strategy (either as a background analysis starting at `startingStep: 1` or as an inline `analysis` step), Argo Rollouts spawns an `AnalysisRun` that polls your observability backend on a fixed interval:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata:
  name: http-slo-check
  namespace: payments
spec:
  args:
    - name: service-name
  metrics:
    - name: error-rate
      interval: 1m
      failureLimit: 2
      successCondition: result[0] <= 0.01
      failureCondition: result[0] > 0.01
      provider:
        prometheus:
          address: http://prometheus-operated.monitoring.svc:9090
          query: |
            sum(rate(http_requests_total{service="{{args.service-name}}",status=~"5.."}[2m]))
            /
            clamp_min(sum(rate(http_requests_total{service="{{args.service-name}}"}[2m])), 1)
```

Notice `clamp_min(..., 1)` in the PromQL denominator: during low-traffic windows or the first seconds after `setWeight: 5`, dividing by zero produces `NaN`, which can cause false failures unless guarded. If `error-rate` exceeds `1%` (`0.01`) twice (`failureLimit: 2`), Argo Rollouts aborts immediately, sets the canary weight to `0%`, scales down the canary `ReplicaSet`, and marks the `Rollout` `Degraded`.

> [!TIP]
> When running Argo Rollouts alongside Argo CD, Argo CD reports the `Rollout` as `Progressing` while paused at a manual or timed step, and `Healthy` once all canary steps complete. If an `AnalysisRun` aborts, Argo CD reports `Degraded` without fighting Argo Rollouts' rollback—because the `Rollout` spec in Git did not change.

## Blue-Green Strategy Architecture

Blue-Green in Argo Rollouts eliminates the need to maintain two separate `Deployment` manifests in Git. You define a single `Rollout` with `activeService` and `previewService`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: billing-worker
  namespace: payments
spec:
  replicas: 4
  selector:
    matchLabels:
      app: billing-worker
  template:
    metadata:
      labels:
        app: billing-worker
    spec:
      containers:
        - name: worker
          image: ghcr.io/acme/billing-worker:v2.1.0
          ports:
            - containerPort: 8080
  strategy:
    blueGreen:
      activeService: billing-active
      previewService: billing-preview
      autoPromotionEnabled: false
      scaleDownDelaySeconds: 300
      prePromotionAnalysis:
        templates:
          - templateName: smoke-test-job
```

### How Argo Rollouts Executes Blue-Green

1. When `image` changes, Argo Rollouts creates a new `ReplicaSet` (green) with a unique `rollouts-pod-template-hash` label and points `billing-preview`'s selector to that hash.
2. Once green pods are `Ready`, `prePromotionAnalysis` runs against `billing-preview`.
3. Because `autoPromotionEnabled: false`, the `Rollout` pauses until an operator promotes it (`kubectl argo rollouts promote billing-worker`) or an external pipeline triggers promotion.
4. On promotion, Argo Rollouts atomically updates `billing-active`'s selector to the green hash.
5. The old blue `ReplicaSet` stays scaled up for `scaleDownDelaySeconds: 300` (5 minutes) so an abort (`kubectl argo rollouts abort billing-worker`) can flip `billing-active` back instantaneously without waiting for pods to cold-start.

## Choosing Between Canary and Blue-Green

| Dimension | Canary | Blue-Green |
| :--- | :--- | :--- |
| **Resource overhead** | Low during early steps (e.g., 1–2 extra pods at 5% traffic) | High during cutover (100% duplicate capacity while both slots run) |
| **Traffic controller requirement** | Needs L7 router (Gateway API, Istio, NGINX, ALB) for fine weights | Works with plain Kubernetes `Service` selectors (no mesh/L7 required) |
| **Blast radius on bug** | Bounded to `setWeight` (e.g., 5% of requests) | 100% of traffic switches at once after promotion |
| **Best fit** | Stateless APIs, high-traffic web services, gradual SLO validation | Monolithic apps, strict version homogeneity requirements, webhook/TCP services |
