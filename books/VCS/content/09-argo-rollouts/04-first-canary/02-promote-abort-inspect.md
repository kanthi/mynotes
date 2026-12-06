---
title: Promote, Abort, Inspect
---

# Promote, Abort, Inspect

Operating a canary rollout requires three routine actions: inspecting the live revision tree, advancing past a manual or timed `pause`, and aborting a degraded release back to the stable baseline. Argo Rollouts exposes these operations through the `kubectl-argo-rollouts` CLI plugin and `Rollout` status conditions.

## Inspecting Live Rollout State

Use `kubectl argo rollouts get rollout` with `--watch` to observe step transitions, `ReplicaSet` ownership, and pod readiness in real time:

```bash
kubectl argo rollouts get rollout payments-api --watch
```

Typical output during a paused `setWeight: 50` step looks like this:

```text
Name:            payments-api
Namespace:       default
Status:          ॥ Paused
Message:         CanaryPauseStep
Strategy:        Canary
  Step:          3/4
  SetWeight:     50
  ActualWeight:  50
Images:          argoproj/rollouts-demo:blue (stable)
                 argoproj/rollouts-demo:green (canary)
Replicas:
  Desired:       5
  Current:       6
  Updated:       3
  Ready:         6
  Available:     6

NAME                                      KIND        STATUS     AGE    INFO
⟳ payments-api                            Rollout     ॥ Paused   12m
├──# revision:2
│  └──⧉ payments-api-7b6f9d8c4b           ReplicaSet  ✔ Healthy  90s    canary
│     ├──□ payments-api-7b6f9d8c4b-4k9xz  Pod         ✔ Running  90s    ready:1/1
│     ├──□ payments-api-7b6f9d8c4b-9m2lp  Pod         ✔ Running  30s    ready:1/1
│     └──□ payments-api-7b6f9d8c4b-p7wqt  Pod         ✔ Running  30s    ready:1/1
└──# revision:1
   └──⧉ payments-api-5c8d4f6a91           ReplicaSet  ✔ Healthy  12m    stable
      ├──□ payments-api-5c8d4f6a91-2v8bn  Pod         ✔ Running  12m    ready:1/1
      ├──□ payments-api-5c8d4f6a91-6x4jr  Pod         ✔ Running  12m    ready:1/1
      └──□ payments-api-5c8d4f6a91-k3n8s  Pod         ✔ Running  12m    ready:1/1
```

Key fields to check during an incident or release review:

- **`Status` and `Message`**: `॥ Paused` (`CanaryPauseStep`) confirms the controller is waiting for promotion; `✖ Degraded` indicates an aborted rollout, failed `AnalysisRun`, or exceeded `progressDeadlineSeconds`.
- **`Step`, `SetWeight`, and `ActualWeight`**: If `SetWeight` is `50` but `ActualWeight` is `20`, canary pods are still starting or failing `readinessProbe`, or the traffic router has not converged.
- **Revision labels (`stable` vs `canary`)**: Confirm which `ReplicaSet` holds `stable` before issuing any rollback or scale command.

For CI/CD pipelines that need a blocking check, `status` exits non-zero if the rollout aborts or fails to converge within `--timeout`:

```bash
kubectl argo rollouts status payments-api --timeout 5m
```

To inspect past revisions and their container images:

```bash
kubectl argo rollouts history payments-api
```

## Promoting a Canary

### Stepping Forward (`promote`)

Running `promote` without flags advances the `Rollout` past the current `pause` step only:

```bash
kubectl argo rollouts promote payments-api
```

If the `steps` array has another `pause` or `analysis` step later, the controller will execute up to that next gate and stop again.

### Skipping Remaining Steps (`promote --full`)

When an emergency hotfix or verified release must bypass all remaining `pause` and `analysis` steps:

```bash
kubectl argo rollouts promote payments-api --full
```

`promote --full` sets `SetWeight` to `100`, scales the canary `ReplicaSet` to the full `spec.replicas` count, promotes it to `stable`, and scales down the previous `stable` `ReplicaSet` after `scaleDownDelaySeconds`.

> [!NOTE]
> `promote` works on both indefinite pauses (`pause: {}`) and timed pauses (`pause: { duration: 10m }`). On a timed pause, it immediately ends the wait timer and advances `currentStepIndex`.

## Aborting and Recovering

### Halting a Bad Release (`abort`)

When canary metrics degrade or logs show regressions, abort the release immediately:

```bash
kubectl argo rollouts abort payments-api
```

Aborting triggers three actions:

1. `status.abort` is set to `true` and `status.phase` transitions to `Degraded` (`RolloutAborted`).
2. Traffic weight reverts to `0%` canary / `100%` stable, and the stable `ReplicaSet` scales back up to `spec.replicas`.
3. After `abortScaleDownDelaySeconds` (default `30`), the canary `ReplicaSet` scales down to `0` pods.

> [!TIP]
> Increase `spec.strategy.canary.abortScaleDownDelaySeconds` (for example, to `300`) in production if your logging agent needs extra time to flush buffers or if engineers inspect crashed canary pods before they are terminated.

### Clearing the Aborted State

An aborted `Rollout` remains in `Degraded` (`abort: true`) until you take an explicit recovery action. Re-applying the exact same broken `spec.template` does **not** clear `abort: true` because the pod template hash has not changed.

There are three ways to exit `Degraded`:

1. **Deploy a new fix**: Change `spec.template` (for example, a new image tag or env var). The controller detects a new pod template hash, clears `abort`, and starts a fresh canary from step `0`.
2. **Roll back to the previous stable revision (`undo`)**:
   ```bash
   kubectl argo rollouts undo payments-api
   ```
   `undo` copies the pod template from the previous `stable` revision (or a specific `--to-revision=N`) into `spec.template` and clears `abort`.
3. **Retry the aborted revision (`retry rollout`)**:
   ```bash
   kubectl argo rollouts retry rollout payments-api
   ```
   Use `retry` only when the failure was transient (such as a temporary registry outage or a flaky external dependency during analysis) and you want to re-run the same `spec.template` from step `0`.

## Failure Modes in Production

### GitOps Drift with Imperative Commands

Commands like `kubectl argo rollouts undo` and `set image` mutate `spec.template` directly in the cluster. If Argo CD or Flux manages the `Rollout` with auto-sync enabled, the GitOps controller will immediately overwrite `spec.template` back to the broken commit in Git.

- **Safe imperative actions under GitOps**: `promote` and `abort` write to `status` and transient controller annotations rather than `spec.template`, so GitOps does not revert them.
- **Safe rollback under GitOps**: Revert the commit in Git rather than running `kubectl argo rollouts undo`, or use `abort` to stop the bleeding at 0% traffic while the Git revert merges.

### Premature `undo` Before `abort`

Running `undo` on a healthy, paused canary immediately replaces `spec.template` with the prior revision and starts a **new** canary rollout of the old image through all `steps`—which is slow if your `steps` include long pauses. Running `abort` first shifts `100%` of traffic back to `stable` immediately without stepping through `steps` in reverse.
