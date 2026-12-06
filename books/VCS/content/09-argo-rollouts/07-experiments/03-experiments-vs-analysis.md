---
title: Experiments vs AnalysisTemplates
---

# Experiments vs AnalysisTemplates

`Experiment` and `AnalysisTemplate` solve different halves of progressive delivery: an `AnalysisTemplate` **measures** an existing workload or external endpoint, whereas an `Experiment` **runs** ephemeral workloads (and optionally attaches `AnalysisTemplate`s to measure them). Choosing the wrong primitive adds unnecessary pod churn or introduces baseline bias.

## Architectural Comparison

| Criterion | `AnalysisTemplate` (Inline or Background) | `Experiment` (Standalone or Step-Embedded) |
| :--- | :--- | :--- |
| **Creates Pods / ReplicaSets?** | No (except when using the `job` metric provider) | Yes — one `ReplicaSet` per `spec.templates[]` |
| **Baseline age** | Compares `canary` against existing long-lived `stable` pods | Spawns fresh `baseline` and `candidate` pods simultaneously |
| **Number of versions** | 2 (`stable` and `canary`) | Arbitrary (2, 3, or more concurrent variants) |
| **Promotes to 100%?** | Gates `Rollout` promotion | Never promotes on its own; tears down pods when done |
| **Cluster capacity overhead** | Zero extra application pods | Extra `replicas` per template on top of `Rollout` |
| **Traffic exposure** | Uses the `Rollout` traffic router or pod count | Requires dedicated Services/routes or traffic mirroring |

## Decision Framework

### Use `AnalysisTemplate` Alone When

- **Standard canary SLO gating**: You want to verify 5xx error rates, p99 latency, or saturation as traffic shifts `5% -> 25% -> 50% -> 100%`. See [Inline vs Background Analysis](../06-analysis-and-prometheus/03-inline-vs-background.md).
- **One-shot smoke or integration tests**: A Kubernetes `Job` inside `AnalysisTemplate.spec.metrics[].provider.job` runs a script (such as `curl`, `k6`, or `pytest`) against the canary Service and exits `0` or `1`. No `Experiment` is needed.
- **External webhook or Datadog/New Relic checks**: You are querying an external APM or synthetic monitor rather than running extra application replicas.

### Use `Experiment` When

- **Eliminating cold-start / warm-cache bias**: Your `stable` pods hold hours of warm JIT state or LRU caches, making direct `canary` vs `stable` latency comparisons noisy. An `Experiment` boots `baseline` and `canary` together so both start cold.
- **Multi-variant A/B/C evaluation**: You want to benchmark three configurations (for example, `v2-default`, `v2-gc-tuned`, and `v2-zstd`) side by side before deciding which image tag to deploy.
- **Dark-launch / shadow validation without touching production `Rollout` state**: You want to deploy a branch build alongside production for 30 minutes under mirrored traffic and automatically garbage-collect it afterward.

## Common Anti-Patterns

### Anti-Pattern 1: Wrapping a `Job` Smoke Test in an `Experiment`

If you only need to run a 30-second verification script against a newly deployed canary, do not create an `Experiment` with a test-runner template. Use an `AnalysisTemplate` with `provider.job` directly in `steps[].analysis`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata:
  name: smoke-test-job
  namespace: payments
spec:
  args:
    - name: target-url
  metrics:
    - name: smoke-check
      provider:
        job:
          spec:
            backoffLimit: 1
            template:
              spec:
                restartPolicy: Never
                containers:
                  - name: smoke
                    image: curlimages/curl:8.11.1
                    command: ["curl", "-fsS", "{{args.target-url}}/healthz"]
```

A `Job` provider finishes immediately on exit code `0`, requires no `Service` selector isolation, and leaves `Rollout` steps clean.

### Anti-Pattern 2: Comparing Unwarmed Canary Against Warm Stable in Latency-Sensitive Services

When a `Rollout` shifts 5% of traffic to a brand-new canary pod and an `AnalysisTemplate` immediately compares `canary` p99 latency against `stable` p99 latency, JVM/V8/Python services frequently fail due to cold caches rather than code regressions. Instead of relaxing latency thresholds to hide the noise, insert a short `steps[].experiment` with `specRef: stable` and `specRef: canary` and `initialDelay: 2m` so both versions are evaluated on equal footing.

### Anti-Pattern 3: Running Long-Lived Experiments Without `ttl` or `duration`

`Experiment` is designed for bounded runs. Leaving `spec.duration` unset without a finite `AnalysisTemplate` turns an `Experiment` into an unmanaged `Deployment` replacement that never scales down. If you need a permanent second version, run a second `Rollout` or `Deployment` with explicit lifecycle management.

## Verification Checklist

Before choosing an `Experiment` over an `AnalysisTemplate`, verify three conditions:

1. **Capacity**: Does the namespace `ResourceQuota` allow `stable + canary + experiment` pods simultaneously?
2. **Isolation**: Do the `Experiment` template labels exclude the production `Service` selector?
3. **Termination**: Is either `spec.duration` set or every `requiredForCompletion` analysis bounded by `count`?

Review [Theory: An Experiment is a Bounded Extra Version](00-theory.md) and [Analysis During Experiments](02-analysis-during-experiments.md) for the exact controller rules governing cleanup and termination.
