---
title: Theory
---

# Theory: Notifications are Observers of Rollout Events

Argo Rollouts notifications implement an asynchronous **observer** around `Rollout` state transitions. The notification engine watches `Rollout` objects via Kubernetes informers, evaluates boolean expressions against their current state, and dispatches formatted payloads to external systems without ever blocking or mutating the rollout's traffic or replica reconciliation.

## Decoupling Observation from Reconciliation

A deployment controller's primary contract is availability: it must promote healthy revisions, abort failed analyses, and scale `ReplicaSet` objects deterministically. External notification endpoints—Slack APIs, PagerDuty webhooks, email relays, or CI status callbacks—fail frequently due to rate limits, expired tokens, or transient DNS issues.

If notification delivery were synchronous inside the `Rollout` reconcile loop, a Slack 429 rate-limit response would stall a critical rollback. Instead, Argo Rollouts embeds `argoproj/notifications-engine` as a separate informer-driven pipeline:

```text
Rollout Reconciler ──► updates Rollout.status (e.g. Paused, Degraded, Healthy)
                              │
                              ▼ (Informer Watch Event)
Notification Engine ──► evaluates Triggers (when: rollout.status.phase == 'Paused')
                              │
                              ▼ (Deduplication via oncePer annotation)
                        renders Template ──► dispatches to Service (Slack / Webhook)
```

Because the engine observes `Rollout` objects after state is persisted to `etcd`, notification latency or delivery errors cannot delay `setWeight`, `activeService` cutovers, or `abort` actions.

## The Four Primitives of the Notification Engine

Every notification flow is composed of four independent primitives:

| Primitive | Role | Example |
| --- | --- | --- |
| **Service** | Transport adapter and credentials for an external sink | `service.slack`, `service.webhook.ci`, `service.pagerduty` |
| **Trigger** | Boolean condition (`when`) and deduplication rule (`oncePer`) evaluated against a `Rollout` | `on-rollout-aborted` when `rollout.status.abort == true` |
| **Template** | Go `text/template` payload defining message text, blocks, or JSON body | `rollout-aborted-msg` formatting namespace, name, and image tag |
| **Subscription** | Binding that pairs a Trigger + Service + Recipient for a specific `Rollout` or globally | `notifications.argoproj.io/subscribe.on-rollout-aborted.slack: ops-deploys` |

Separating these four primitives prevents duplication: one `service.slack` configuration serves every team, one `trigger.on-rollout-paused` expression works across all applications, and individual `Rollout` manifests only declare which channel should receive alerts.

## Edge-Triggered Semantics and `oncePer` Deduplication

Kubernetes informers fire update events on every status subresource change and on periodic cache resyncs (typically every 10–30 minutes). Without deduplication, a `Rollout` sitting in `Paused` state for two hours would page engineers on every resync.

Argo Rollouts solves this with `oncePer` on triggers. When a trigger fires, the engine evaluates `oncePer` (for example, `rollout.status.currentPodHash`) and writes a receipt into `Rollout.metadata.annotations` under `notified.notifications.argoproj.io`:

```yaml
metadata:
  annotations:
    notified.notifications.argoproj.io/on-rollout-paused-slack-ops-deploys: '{"key":"64b8d9c7f2"}'
```

On subsequent informer events, the engine checks whether the computed `oncePer` key matches the stored annotation. If it matches, the trigger is suppressed; when a new revision produces a new `currentPodHash`, the key changes and the notification fires again.

> [!IMPORTANT]
> Choosing the wrong `oncePer` expression causes either **notification storms** (if `oncePer` is omitted or tied to a timestamp) or **missed alerts** (if `oncePer` is tied to `rollout.metadata.name`, which never changes across deployments). Always bind `oncePer` to a revision-specific field such as `rollout.status.currentPodHash` or `rollout.metadata.annotations['deployment.kubernetes.io/revision']`.

## Failure Boundaries

- **At-most-once vs at-least-once**: If the controller writes the `notified` annotation only after the HTTP POST succeeds, a crash right after sending can produce one duplicate; if a webhook times out after receiving the payload, retries can also duplicate. Downstream webhook receivers should treat rollout notifications as idempotent status updates.
- **Annotation size limits**: Kubernetes enforces a 256 KB limit on total object metadata. If a `Rollout` has dozens of triggers or historical `notified` entries, keep `oncePer` keys short (such as pod hashes rather than full JSON blobs).

To see how the engine is packaged, configured via `ConfigMap` and `Secret`, and scoped across namespaces, continue to [Notification Architecture](01-architecture-and-scope.md).
