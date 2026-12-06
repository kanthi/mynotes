---
title: AnalysisTemplate and AnalysisRun
---

# AnalysisTemplate and AnalysisRun

Argo Rollouts separates **definition** from **execution** using two Custom Resources:

- **`AnalysisTemplate`** (namespaced) or **`ClusterAnalysisTemplate`** (cluster-scoped): A reusable blueprint defining metrics, provider endpoints, arguments, and thresholds.
- **`AnalysisRun`** (namespaced): An immutable execution instance created by a `Rollout` or `Experiment` for a specific revision, recording every measurement timestamp, value, and phase (`Running`, `Successful`, `Failed`, `Inconclusive`, `Error`).

This split mirrors `Deployment` / `Job` or `CronJob` / `Job`: you maintain one parameterized `ClusterAnalysisTemplate` across dozens of services, while Argo Rollouts generates a fresh `AnalysisRun` per release.

## Parameterizing with `spec.args`

`AnalysisTemplate` supports `spec.args` with `{{args.<name>}}` substitution inside queries. Arguments can be static strings passed by the `Rollout`, or dynamically resolved by the controller using `valueFrom`:

- `podTemplateHashValue: Latest` resolves to the canary `ReplicaSet`'s `rollouts-pod-template-hash`.
- `podTemplateHashValue: Stable` resolves to the stable `ReplicaSet`'s `rollouts-pod-template-hash`.
- `fieldRef` resolves fields from the `Rollout` object itself (such as `metadata.namespace` or `metadata.name`).

## Runnable `AnalysisTemplate` with Prometheus

The following `AnalysisTemplate` checks two Prometheus metrics for the canary revision: HTTP `5xx` error rate (`<= 1%`) and `p99` request latency (`<= 500ms`), evaluated every `30s` after an initial `60s` warm-up.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata:
  name: http-canary-check
  namespace: shop
spec:
  args:
    - name: service-name
    - name: canary-hash
  metrics:
    - name: error-rate
      initialDelay: 60s
      interval: 30s
      count: 4
      failureLimit: 1
      successCondition: len(result) == 0 || result[0] <= 0.01
      provider:
        prometheus:
          address: http://prometheus-operated.monitoring.svc:9090
          query: |
            (
              sum(rate(http_requests_total{service="{{args.service-name}}",rollouts_pod_template_hash="{{args.canary-hash}}",status=~"5.."}[2m]))
              /
              (sum(rate(http_requests_total{service="{{args.service-name}}",rollouts_pod_template_hash="{{args.canary-hash}}"}[2m])) > 0)
            ) or vector(0)
    - name: p99-latency-seconds
      initialDelay: 60s
      interval: 30s
      count: 4
      failureLimit: 1
      successCondition: len(result) == 0 || result[0] <= 0.5
      provider:
        prometheus:
          address: http://prometheus-operated.monitoring.svc:9090
          query: |
            histogram_quantile(
              0.99,
              sum(rate(http_request_duration_seconds_bucket{service="{{args.service-name}}",rollouts_pod_template_hash="{{args.canary-hash}}"}[2m])) by (le)
            )
```

Bind this template to a `Rollout` step using `analysis.templates` and `args`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: checkout
  namespace: shop
spec:
  replicas: 4
  selector:
    matchLabels:
      app: checkout
  template:
    metadata:
      labels:
        app: checkout
    spec:
      containers:
        - name: app
          image: argoproj/rollouts-demo:blue
          ports:
            - containerPort: 8080
  strategy:
    canary:
      analysis:
        successfulRunHistoryLimit: 5
        unsuccessfulRunHistoryLimit: 5
      steps:
        - setWeight: 25
        - analysis:
            templates:
              - templateName: http-canary-check
            args:
              - name: service-name
                value: checkout
              - name: canary-hash
                valueFrom:
                  podTemplateHashValue: Latest
        - setWeight: 100
```

> [!NOTE]
> Use `clusterScope: true` on a template entry (`templateName: global-http-check`, `clusterScope: true`) when referencing a `ClusterAnalysisTemplate` instead of a namespaced `AnalysisTemplate`.

## Inspecting an `AnalysisRun`

When the `Rollout` reaches the `analysis` step, Argo Rollouts creates an `AnalysisRun` named `<rollout>-<hash>-<stepIndex>`:

```bash
kubectl -n shop argo rollouts get rollout checkout --watch
```

```text
NAME                                      KIND         STATUS     AGE    INFO
⟳ checkout                                Rollout      ॥ Running  3m
├──# revision:2
│  ├──⧉ checkout-7b6f9d8c4b               ReplicaSet   ✔ Healthy  2m     canary
│  └──α checkout-7b6f9d8c4b-2             AnalysisRun  ◌ Running  90s    ✔ 2
└──# revision:1
   └──⧉ checkout-5c8d4f6a91               ReplicaSet   ✔ Healthy  3m     stable
```

To inspect individual metric measurements, query results, and exact failure messages on the `AnalysisRun`:

```bash
kubectl -n shop get analysisrun checkout-7b6f9d8c4b-2 -o yaml
```

Check `status.metricResults[].measurements[]`—each entry records `value`, `phase`, `startedAt`, and `finishedAt`, making post-mortem triage straightforward when a canary aborts.

## Retention and Housekeeping

Every release creates one or more `AnalysisRun` objects. Without retention limits, long-lived clusters accumulate thousands of completed `AnalysisRun` resources in `etcd`. Always set `successfulRunHistoryLimit` and `unsuccessfulRunHistoryLimit` (under `spec.strategy.canary.analysis` or `spec.analysis`) to a bounded number such as `5` or `10`.

## Failure Modes

### Unresolved `{{args.*}}` or Missing `args`

If `AnalysisTemplate` declares an argument without a default `value` and the `Rollout` omits it, the `AnalysisRun` fails immediately with `InvalidSpec` before querying Prometheus. Give shared `ClusterAnalysisTemplate` arguments sensible defaults where possible (`value: "0.01"` for error thresholds) so teams only override what they need.

### Label Name Mismatch (`rollouts-pod-template-hash` vs `rollouts_pod_template_hash`)

Kubernetes pod labels use hyphens (`rollouts-pod-template-hash`), while Prometheus metric labels sanitize hyphens to underscores (`rollouts_pod_template_hash`). Using hyphens in PromQL returns `0` matches silently. Always verify exact label names in Prometheus before enabling an analysis gate.

### Prometheus `address` Unreachable or Missing Auth

The Argo Rollouts controller executes Prometheus queries from its own pod (typically in the `argo-rollouts` namespace). If `address` uses a short service name (`http://prometheus:9090`) instead of an FQDN (`http://prometheus-operated.monitoring.svc:9090`), or if Prometheus requires bearer-token authentication not configured on the `Rollout` controller, every measurement enters `Error`, exhausting `consecutiveErrorLimit` and aborting the release.
