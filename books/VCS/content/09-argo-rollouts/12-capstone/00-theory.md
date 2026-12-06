---
title: Theory
---

# Theory: One Loop from Commit to Careful Traffic

In production GitOps, CI, Argo CD, and Argo Rollouts form a single closed control loop: CI builds an immutable artifact and updates Git, Argo CD reconciles Git into Kubernetes resources, and Argo Rollouts gates traffic progression using live telemetry and automated rollback. Separating these responsibilities prevents both premature traffic exposure and manual deployment bottlenecks.

## Responsibility Boundaries Across the Loop

| Stage | Owner | Input | Output / Gate |
| :--- | :--- | :--- | :--- |
| Build & Attest | CI Pipeline | Source commit | Signed container image + Git manifest PR/commit |
| Desired State Sync | Argo CD | Git repository | `Rollout`, `AnalysisTemplate`, `HTTPRoute`/`Service` applied |
| Progressive Execution | Argo Rollouts | `Rollout.spec` + `ReplicaSet`s | Weighted traffic shifts (`setWeight`), pauses, `AnalysisRun`s |
| Automated Verification | `AnalysisTemplate` | Prometheus / Datadog / Webhook | `Successful` -> advance; `Failed` -> abort & revert to `stableRS` |
| Human Visibility | Notifications Engine | `Rollout` phase transitions | Slack/PagerDuty alerts on pause, completion, or abort |

## Why Argo CD Sync Status Diverges from Rollout Health

A `Rollout` paused at `setWeight: 20` is **Synced** in Argo CD (Kubernetes matches Git) while its **Health** is `Progressing` or `Suspended`, not `Healthy`. Treating `Suspended` as a failure breaks GitOps automation; instead, Argo CD's built-in resource health check for `argoproj.io/Rollout` distinguishes:

- **`Progressing`:** Canary steps or analysis are actively running.
- **`Suspended`:** The `Rollout` is intentionally waiting at an indefinite `pause: {}` for human promotion or an external webhook.
- **`Healthy`:** The new revision reached 100% weight and passed all inline/background checks.
- **`Degraded`:** The `Rollout` aborted (failed `AnalysisRun` or `progressDeadlineSeconds` exceeded) and shifted 100% of traffic back to `stableRS`.

> [!IMPORTANT]
> Never configure CI to wait blindly for Argo CD `Healthy` on a `Rollout` that includes an indefinite `pause: {}`. Either use time-bounded pauses (`pause: {duration: 5m}`) with automated `AnalysisTemplate` gates, or have CI exit once Argo CD reaches `Synced` and notify reviewers via Slack to run `kubectl argo rollouts promote`.

## Avoiding Feedback Loops Between Controllers

Three subtle interactions can destabilize the end-to-end loop if misconfigured:

1. **Argo CD `selfHeal` vs. `trafficRouting` mutations:** Argo Rollouts mutates `HTTPRoute` weights, `VirtualService` subsets, or `Ingress` annotations in-cluster. If Argo CD also manages that `HTTPRoute` without ignoring `.spec.rules`, `selfHeal: true` resets canary weights back to `100/0` mid-rollout. Configure `ignoreDifferences` on the managed route fields (or let Argo Rollouts manage a dedicated canary route).
2. **Rollback in cluster vs. Git state:** When an `AnalysisRun` fails, Argo Rollouts aborts and shifts 100% of traffic back to `stableRS` immediately, **without** reverting the image tag in Git. Git still holds the bad image tag, and Argo CD stays `Synced` (`Degraded`). Fix forward or revert the Git commit so the next sync does not re-attempt the broken revision, or trigger a fresh `Rollout` with a patched artifact.
3. **HPA scaling during canary steps:** A `HorizontalPodAutoscaler` scaling the `Rollout` during a 5% canary can skew pod-count ratios if `trafficRouting` is not used (replica-count canary). When using L7 `trafficRouting` (Gateway API, Istio, NGINX), traffic weight stays exact regardless of replica count; without `trafficRouting`, keep canary steps short or freeze HPA min/max bounds during sensitive windows.

## End-to-End Verification Checklist

Before declaring a progressive delivery pipeline production-ready:

1. **Simulated bad release:** Deploy a revision that returns HTTP `500` on `/health` or `/api` and confirm `AnalysisRun` fails, `Rollout` aborts to `stableRS`, and Slack receives `on-rollout-aborted`.
2. **Argo CD sync isolation:** Confirm `HTTPRoute` / `VirtualService` weight changes during a canary step do not trigger an Argo CD `OutOfSync` revert loop.
3. **Rollback recovery:** Confirm that reverting the bad commit in Git (or pushing a fixed tag) cleanly transitions the `Rollout` out of `Degraded` into a new `Progressing -> Healthy` cycle.
