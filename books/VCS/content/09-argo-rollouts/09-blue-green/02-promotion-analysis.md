---
title: Promotion Analysis
---

# Promotion Analysis

Blue-Green rollouts support two automated verification hooks: `prePromotionAnalysis`, which validates the preview stack before `activeService` switches, and `postPromotionAnalysis`, which monitors live production traffic immediately after `activeService` cuts over to the new revision.

## Lifecycle of Pre- and Post-Promotion Analysis

Argo Rollouts executes analysis at distinct points around the `activeService` cutover:

```text
Green RS Ready ──► previewService updated
                         │
                         ▼
                 prePromotionAnalysis (tests previewService)
                         │
              ┌──────────┴──────────┐
           Failed               Successful
              │                     │
              ▼                     ▼
       Abort Rollout     Pause (if autoPromotionEnabled: false)
                         or autoPromote after autoPromotionSeconds
                                    │
                                    ▼
                        activeService updated (Cutover)
                                    │
                                    ▼
                        postPromotionAnalysis (tests live activeService)
                                    │
                         ┌──────────┴──────────┐
                      Failed               Successful
                         │                     │
                         ▼                     ▼
                  Auto-Rollback        Wait scaleDownDelaySeconds
               (activeService -> Blue)  ──► Scale down Blue RS
```

- **`prePromotionAnalysis`**: Starts once the preview `ReplicaSet` is available and `previewService` points to it. If the `AnalysisRun` fails or errors, the rollout aborts without ever exposing production users to the new revision.
- **`postPromotionAnalysis`**: Starts immediately after `activeService` switches to the new `ReplicaSet`. If it fails, Argo Rollouts automatically aborts and switches `activeService` back to the previous `ReplicaSet`—provided `scaleDownDelaySeconds` has not expired.

> [!IMPORTANT]
> Make `scaleDownDelaySeconds` longer than the total duration of `postPromotionAnalysis`. If `scaleDownDelaySeconds` is `30` (the default) and `postPromotionAnalysis` runs for 3 minutes before failing, the old `ReplicaSet` will already be scaling down or scaled to zero when the rollback triggers, causing a cold-start outage.

## Configuring `prePromotionAnalysis` and `postPromotionAnalysis`

A common production pattern pairs a Kubernetes `Job`-based smoke test in `prePromotionAnalysis` (targeting `previewService`) with a Prometheus error-rate query in `postPromotionAnalysis` (targeting live production metrics).

First, define the two `AnalysisTemplate` resources:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata:
  name: preview-smoke-test
  namespace: production
spec:
  args:
    - name: preview-url
  metrics:
    - name: smoke-suite
      provider:
        job:
          spec:
            backoffLimit: 1
            activeDeadlineSeconds: 120
            template:
              spec:
                restartPolicy: Never
                containers:
                  - name: smoke
                    image: curlimages/curl:8.11.1
                    command:
                      - sh
                      - -c
                      - |
                        set -eu
                        curl -fsS "{{args.preview-url}}/healthz"
                        curl -fsS "{{args.preview-url}}/api/v1/status"
---
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata:
  name: active-http-success-rate
  namespace: production
spec:
  args:
    - name: service-name
  metrics:
    - name: success-rate
      interval: 30s
      count: 6
      failureLimit: 1
      successCondition: result[0] >= 0.99
      provider:
        prometheus:
          address: http://prometheus-operated.monitoring.svc:9090
          query: |
            sum(rate(http_requests_total{service="{{args.service-name}}",status!~"5.."}[1m]))
            /
            sum(rate(http_requests_total{service="{{args.service-name}}"}[1m]))
```

Wire both templates into `spec.strategy.blueGreen` on the `Rollout`:

```yaml
  strategy:
    blueGreen:
      activeService: billing-api-active
      previewService: billing-api-preview
      autoPromotionEnabled: false
      scaleDownDelaySeconds: 600
      prePromotionAnalysis:
        templates:
          - templateName: preview-smoke-test
        args:
          - name: preview-url
            value: http://billing-api-preview.production.svc.cluster.local
      postPromotionAnalysis:
        templates:
          - templateName: active-http-success-rate
        args:
          - name: service-name
            value: billing-api-active
```

Here, `postPromotionAnalysis` samples every 30 seconds for `count: 6` iterations (3 minutes total), well inside `scaleDownDelaySeconds: 600` (10 minutes).

## Inspecting AnalysisRuns During a Rollout

List and inspect the `AnalysisRun` objects spawned by the `Rollout`:

```bash
kubectl get analysisrun -n production -l app=billing-api
kubectl argo rollouts get rollout billing-api -n production
```

If a `Job`-based `prePromotionAnalysis` fails, inspect the underlying Job and Pod logs directly:

```bash
kubectl get jobs -n production --sort-by=.metadata.creationTimestamp
kubectl logs -n production job/<analysis-job-name>
```

## Failure Modes

### `prePromotionAnalysis` Queries `activeService` by Mistake

A frequent misconfiguration is passing `http://billing-api-active` or querying `service="billing-api-active"` in `prePromotionAnalysis`. That tests the *old* Blue stack, passes every time, and gives false confidence before cutting over to a broken Green revision. Always verify that `prePromotionAnalysis` targets `previewService` or pods carrying the preview `rollouts-pod-template-hash`.

### `NaN` or Empty Results in `postPromotionAnalysis`

If `activeService` receives zero traffic (for example, during an overnight deploy window or in a staging cluster), `sum(rate(http_requests_total[1m]))` evaluates to `0`, making `0 / 0 = NaN`. In Prometheus, `NaN >= 0.99` evaluates to `false`, causing `postPromotionAnalysis` to abort a healthy rollout. Guard the expression with `or vector(1)` or require minimum request volume before failing:

```promql
(
  sum(rate(http_requests_total{service="{{args.service-name}}",status!~"5.."}[1m]))
  /
  sum(rate(http_requests_total{service="{{args.service-name}}"}[1m]))
) or vector(1)
```

### Hung `Job` Blocks Promotion Indefinitely

A `Job` without `activeDeadlineSeconds` that hangs on a deadlocked database call or unreachable external endpoint leaves the `AnalysisRun` in `Running` indefinitely. Always set `activeDeadlineSeconds` on `job` providers so hung tests fail deterministically and trigger an abort.

Once analysis gates are configured, operators need clear procedures for manual promotion, aborting, and rolling back revisions—covered in [Promote and Rollback](03-promote-and-rollback.md).
