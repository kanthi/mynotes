---
title: Theory
---
# Theory: A Step is a Promise About Traffic or Replicas, Then a Pause

A canary release is not a single action; it is a sequence of controlled exposure windows. In Argo Rollouts, `spec.strategy.canary.steps` encodes that sequence as an ordered list of promises: **change traffic or replica capacity, then hold steady long enough to observe the result**.

## Sequential Execution of `steps`

The controller tracks progress with `status.currentStepIndex` (zero-based). When `spec.template` changes on an already-healthy `Rollout`, `currentStepIndex` resets to `0` and the controller executes one step at a time:

1. **`setWeight: <0-100>`**: Establishes the target percentage of traffic routed to the `canary` `ReplicaSet`.
   - With a `TrafficRouter`, the controller updates the router weights (`HTTPRoute`, `VirtualService`, `Ingress`, or ALB) and scales `canary` pods as needed (by default, matching `replicas * setWeight%`, minimum 1 pod when weight > 0).
   - Without a `TrafficRouter`, the controller approximates `setWeight` by scaling `canary` and `stable` `ReplicaSet`s proportionally.
2. **`setCanaryScale`**: Overrides the default replica calculation for the canary `ReplicaSet` independently of `setWeight`:
   - `replicas: N` — runs an exact number of canary pods (useful for warming 2 pods before routing 5% traffic).
   - `weight: P` — sizes canary pods to `P%` of `spec.replicas`.
   - `matchTrafficWeight: true` — restores default coupling to `setWeight`.
3. **`pause`**: Halts progression at the current `currentStepIndex`.
   - `pause: { duration: 5m }` — holds for 5 minutes, then automatically advances `currentStepIndex`.
   - `pause: {}` — holds indefinitely in `Paused` phase until an operator or CI gate runs `kubectl argo rollouts promote`.
4. **`analysis`**: Instantiates an `AnalysisRun` from an `AnalysisTemplate` and blocks advancement until the `AnalysisRun` reaches `Successful`.
5. **`experiment`**: Launches an ephemeral `Experiment` and blocks until its `duration` completes and any embedded `analyses` succeed.

## Why `setWeight` Must Be Paired with `pause` or `analysis`

A `setWeight` step completes as soon as the canary pods are `Ready` and the `TrafficRouter` acknowledges the weight update—often in a few seconds. Without a subsequent `pause` or `analysis` step, the controller immediately advances to the next `setWeight`:

```yaml
# Anti-pattern: races to 100% before Prometheus scrapes a single sample
steps:
  - setWeight: 10
  - setWeight: 50
  - setWeight: 100
```

Prometheus default scrape intervals (`15s`–`30s`) and `rate(...[1m])` windows need time to accumulate data from the canary pods. Pairing every exposure increase with a hold window gives telemetry and alerting pipelines time to react:

```yaml
steps:
  - setWeight: 10
  - pause: { duration: 2m }
  - analysis:
      templates:
        - templateName: http-error-rate
  - setWeight: 50
  - pause: { duration: 5m }
```

> [!IMPORTANT]
> If you omit `setWeight: 100` at the end of `steps`, Argo Rollouts automatically promotes the canary `ReplicaSet` to `stable` (100% traffic) once the final step in `steps` completes.

## Mid-Rollout Revision Changes

If a new commit updates `spec.template` while the `Rollout` is `Paused` at step `3` of `6`:

- The controller does **not** resume from step `3` with the new image.
- It creates a brand-new `ReplicaSet` for the latest `currentPodHash`, resets `currentStepIndex` to `0`, and leaves `status.stableRS` pinned to the last fully promoted revision.
- The superseded intermediate canary `ReplicaSet` scales down to `0` after `scaleDownDelaySeconds`.

This guarantee ensures every new artifact passes through the initial low-weight canary gates from the beginning, never inheriting trust earned by an earlier unpromoted build.

## Failure Modes

- **Coarse rounding without a `TrafficRouter`:** With `replicas: 3` and no `TrafficRouter`, `setWeight: 10` rounds `3 * 0.10 = 0.3` to `0` or `1` pod (`0%` or `33%` traffic). Use `setCanaryScale` + a `TrafficRouter` whenever small canary percentages (`1%`–`10%`) matter.
- **Unbounded `pause: {}` accumulation:** Leaving a `Rollout` indefinitely paused blocks subsequent deployments from cleaning up cleanly and keeps two `ReplicaSet`s scaled. Pair manual `pause: {}` gates with chat/Slack notifications or CI timeouts so paused rollouts are either promoted or aborted promptly.
- **Blocking `readinessProbe` deadlock:** A `setWeight` step cannot complete until the new canary `ReplicaSet` reaches the required ready pod count. If the new image fails its `readinessProbe`, the `Rollout` stalls in `Progressing` until `progressDeadlineSeconds` expires and marks it `Degraded`.

Put these step mechanics into practice in [Canary Steps](01-canary-steps.md).
