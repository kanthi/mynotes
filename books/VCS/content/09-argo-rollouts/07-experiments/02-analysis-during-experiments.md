---
title: Analysis During Experiments
---

# Analysis During Experiments

Running versions side by side only becomes automated validation when `spec.analyses[]` binds one or more `AnalysisTemplate`s to the `Experiment` lifecycle. The Experiment controller waits until every template's pods are available, injects each template's generated `podTemplateHash` into `AnalysisRun` arguments, and gates `Experiment` completion on those runs.

## Passing Template Hashes to AnalysisTemplates

Every entry in `Experiment.spec.templates[]` receives a deterministic `rollouts-pod-template-hash` label from the controller. You reference that hash inside `spec.analyses[].args` using template interpolation (`{{templates.<template-name>.podTemplateHash}}`):

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Experiment
metadata:
  name: checkout-latency-comparison
  namespace: payments
spec:
  duration: 10m
  templates:
    - name: baseline
      replicas: 2
      selector:
        matchLabels:
          app: checkout-exp
          variant: baseline
      template:
        metadata:
          labels:
            app: checkout-exp
            variant: baseline
        spec:
          containers:
            - name: checkout
              image: ghcr.io/acme/checkout:v4.1.0
    - name: candidate
      replicas: 2
      selector:
        matchLabels:
          app: checkout-exp
          variant: candidate
      template:
        metadata:
          labels:
            app: checkout-exp
            variant: candidate
        spec:
          containers:
            - name: checkout
              image: ghcr.io/acme/checkout:v4.2.0-rc1
  analyses:
    - name: p99-ratio-check
      templateName: compare-p99-latency
      requiredForCompletion: true
      args:
        - name: baseline-hash
          value: "{{templates.baseline.podTemplateHash}}"
        - name: candidate-hash
          value: "{{templates.candidate.podTemplateHash}}"
```

On the `AnalysisTemplate` side, `baseline-hash` and `candidate-hash` filter Prometheus metrics to the exact pods created for this specific `Experiment` run—preventing metrics from previous experiments or production pods from contaminating the comparison:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata:
  name: compare-p99-latency
  namespace: payments
spec:
  args:
    - name: baseline-hash
    - name: candidate-hash
  metrics:
    - name: p99-latency-ratio
      initialDelay: 1m
      interval: 30s
      count: 15
      failureLimit: 2
      inconclusiveLimit: 3
      failureCondition: len(result) > 0 && !isNaN(result[0]) && result[0] > 1.15
      provider:
        prometheus:
          address: http://prometheus-operated.monitoring.svc.cluster.local:9090
          query: |
            histogram_quantile(0.99,
              sum(rate(http_request_duration_seconds_bucket{
                rollouts_pod_template_hash="{{args.candidate-hash}}"
              }[2m])) by (le)
            )
            /
            histogram_quantile(0.99,
              sum(rate(http_request_duration_seconds_bucket{
                rollouts_pod_template_hash="{{args.baseline-hash}}"
              }[2m])) by (le)
            )
```

Here, `p99-latency-ratio` aborts the `Experiment` if the candidate's p99 latency exceeds 1.15x the fresh baseline's p99 latency more than twice. Setting `initialDelay: 1m` skips the first minute of JVM/Go warmup and Prometheus scrape alignment.

## How `duration` and `requiredForCompletion` Interact

An `Experiment` coordinates two clocks: `spec.duration` and the completion of each `AnalysisRun` in `spec.analyses[]`. Their interaction depends on `requiredForCompletion`:

| `spec.duration` | `requiredForCompletion` | Behavior |
| :--- | :--- | :--- |
| Set (e.g., `10m`) | `false` (default) | If `duration` expires first, the controller stops the `AnalysisRun` and marks the `Experiment` `Successful` (assuming no prior failures). |
| Set (e.g., `10m`) | `true` | When `duration` expires, the `Experiment` remains `Running` until this `AnalysisRun` reaches a terminal state. |
| Omitted | `false` or `true` | `Experiment` runs until all analyses finish; an unbounded analysis (no `count`) runs indefinitely. |

In the manifest above, `initialDelay: 1m` plus `15 * 30s = 7.5m` takes `8.5 minutes`—finishing inside the `10m` `duration`. Even if Prometheus scrapes are delayed and the analysis takes `10.5 minutes`, `requiredForCompletion: true` ensures the `Experiment` waits for all 15 measurements rather than cutting off the final checks at `10m`.

> [!IMPORTANT]
> If **any** `AnalysisRun` (whether `requiredForCompletion` is `true` or `false`) enters `Failed`, `Error`, or `Inconclusive`, the `Experiment` aborts immediately without waiting for `spec.duration` to finish.

## Inspecting Experiment Analyses

When an `Experiment` fails inside a `Rollout` step, inspect the `Experiment` first to locate its child `AnalysisRun`s:

```bash
# List Experiments owned by or related to a Rollout
kubectl get experiments.argoproj.io -n payments

# View detailed template and analysis statuses
kubectl argo rollouts get experiment checkout-latency-comparison -n payments
```

For `Rollout`-embedded experiments (`steps[].experiment`), a failed `Experiment` immediately transitions the parent `Rollout` to `Degraded` (`RolloutAborted`) and restores traffic to `stable`, following the same abort path covered in [Success, Failure, Aborts](../06-analysis-and-prometheus/02-success-failure-aborts.md).

## Common Failure Modes

- **`count` omitted with `requiredForCompletion: true`**: Because the `AnalysisRun` never terminates on its own, the `Experiment` ignores `spec.duration` and stays `Running` forever. Always set `count` on metrics in `requiredForCompletion: true` templates.
- **Shadow traffic missing from candidate metrics**: If you mirror traffic via Istio `mirror` or Gateway API `requestMirror`, mirrored requests may lack response codes or emit metrics under a different `reporter` label (e.g., `source` vs `destination`). Verify in Prometheus that both `{{args.baseline-hash}}` and `{{args.candidate-hash}}` produce non-empty series before relying on the ratio.
- **Mismatched `initialDelay` and `duration`**: Setting `initialDelay: 5m` on an `Experiment` with `duration: 5m` and `requiredForCompletion: false` terminates the `AnalysisRun` before its first measurement ever executes.

Next, see [Experiments vs AnalysisTemplates](03-experiments-vs-analysis.md) for when to choose an `Experiment` over a standalone `AnalysisTemplate`.
