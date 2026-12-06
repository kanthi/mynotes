---
title: Promote and Rollback
---

# Promote and Rollback

Once a Blue-Green preview stack passes readiness probes and any `prePromotionAnalysis`, promotion switches `activeService` to the new `ReplicaSet`. Rolling back either aborts an active transition or reverts a completed rollout to an earlier revision.

## Manual and Timed Promotion

Promotion behavior is governed by two fields in `spec.strategy.blueGreen`:

| Configuration | Behavior |
| --- | --- |
| `autoPromotionEnabled: true` (default) | Promotes as soon as preview pods are ready and `prePromotionAnalysis` succeeds. |
| `autoPromotionEnabled: false` | Pauses indefinitely until an operator runs `kubectl argo rollouts promote`. |
| `autoPromotionEnabled: false` + `autoPromotionSeconds: 600` | Pauses for up to 10 minutes for manual verification, then promotes automatically if not aborted. |

Promote a paused Blue-Green rollout manually:

```bash
kubectl argo rollouts promote billing-api -n production
```

If `previewReplicaCount` was set lower than `spec.replicas`, Argo Rollouts scales the preview `ReplicaSet` up to `spec.replicas` first and waits for all new pods to become `Ready` before updating `activeService.spec.selector`.

## Warm Retention with `scaleDownDelaySeconds`

After `activeService` switches to the Green `ReplicaSet`, Argo Rollouts does not immediately delete the Blue `ReplicaSet`. Instead, it waits for `scaleDownDelaySeconds` (default `30`) before scaling Blue down to `0` replicas:

```yaml
  strategy:
    blueGreen:
      activeService: billing-api-active
      previewService: billing-api-preview
      scaleDownDelaySeconds: 900
      scaleDownDelayRevisionLimit: 2
      abortScaleDownDelaySeconds: 300
```

- **`scaleDownDelaySeconds: 900`**: Keeps the previous active `ReplicaSet` warm for 15 minutes after cutover. If users or `postPromotionAnalysis` detect a regression within that window, flipping `activeService` back to Blue takes milliseconds with zero pod startup delay.
- **`scaleDownDelayRevisionLimit: 2`**: Caps how many old `ReplicaSet` objects remain scaled up simultaneously if multiple deployments happen back-to-back within the `scaleDownDelaySeconds` window, preventing unbounded cluster resource growth.
- **`abortScaleDownDelaySeconds: 300`**: When a rollout is aborted, keeps the failed preview `ReplicaSet` alive for 5 minutes so engineers can collect logs, heap dumps, or `kubectl exec` diagnostics before scaling it to zero.

> [!WARNING]
> Leaving `scaleDownDelaySeconds` at its 30-second default in production leaves almost no time for human detection or multi-minute `postPromotionAnalysis` before the old stack scales down. Set `scaleDownDelaySeconds` to at least `300`–`900` seconds for critical services.

## `abort` vs `undo`: Choosing the Right Rollback

Argo Rollouts provides two distinct rollback commands depending on whether the rollout is still in progress or has already completed:

### Aborting an In-Progress or Post-Promotion Rollout (`abort`)

Use `abort` when the rollout is paused at preview, running `prePromotionAnalysis`, or running `postPromotionAnalysis` after cutover:

```bash
kubectl argo rollouts abort billing-api -n production
```

What `abort` does:

1. If `activeService` had already cut over (for example, during `postPromotionAnalysis`), Argo Rollouts immediately patches `activeService.spec.selector` back to the previous stable `rollouts-pod-template-hash`.
2. The Rollout transitions to `Degraded` status to signal that the desired `spec.template` failed to roll out.
3. The aborted preview `ReplicaSet` scales down after `abortScaleDownDelaySeconds`.

Because the Rollout's `spec.template` still holds the broken image, `abort` does **not** mutate your manifest. To recover from `Degraded`, either deploy a fixed image or run `retry` if the failure was transient:

```bash
kubectl argo rollouts retry rollout billing-api -n production
```

### Rolling Back a Completed Rollout (`undo`)

Once `postPromotionAnalysis` succeeds and `scaleDownDelaySeconds` finishes (or if no `postPromotionAnalysis` was configured and cutover completed), the rollout is `Healthy`. `abort` has no effect on a completed rollout. Instead, use `undo`:

```bash
# Inspect revision history
kubectl argo rollouts history billing-api -n production

# Roll back to the previous revision (or pass --to-revision=N)
kubectl argo rollouts undo billing-api -n production
```

`undo` copies the pod template from the target revision onto the `Rollout`, creating a new rollout cycle that provisions (or re-scales) the older revision and runs your normal `blueGreen` promotion gates.

> [!CAUTION]
> In a GitOps environment (such as Argo CD with auto-sync enabled), running `kubectl argo rollouts undo` creates a discrepancy between the live `Rollout` and Git. Argo CD will immediately sync the broken revision back out unless you revert the commit in Git or disable auto-sync before running `undo`.

## Failure Modes

### Node Exhaustion During `undo` or `promote`

If your cluster is near capacity and `requiredDuringSchedulingIgnoredDuringExecution` pod anti-affinity rules prevent two pods from landing on the same node, scaling up a preview `ReplicaSet` (or scaling up an old `ReplicaSet` during `undo` after `scaleDownDelaySeconds` expired) can leave pods stuck in `Pending`. Prefer `preferredDuringSchedulingIgnoredDuringExecution` for anti-affinity on Blue-Green workloads or ensure node autoscaling headroom covers 200% peak replicas.

### Long-Lived Connections Outliving Cutover

Flipping `activeService.spec.selector` only routes *new* TCP/TLS connections to the new `ReplicaSet`. Existing gRPC streams, WebSockets, or HTTP/2 connection pools remain connected to Blue pods until `scaleDownDelaySeconds` expires and Blue pods receive `SIGTERM`. Set `terminationGracePeriodSeconds` high enough for in-flight requests to drain cleanly, and configure client-side max connection age (`maxConnectionAge` in gRPC) so persistent clients rebalance promptly after cutover.
