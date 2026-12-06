---
title: Notification Architecture
---

# Notification Architecture

Unlike Argo CD—which runs notifications in a dedicated `argocd-notifications-controller` Deployment—Argo Rollouts embeds the notification engine directly inside the `argo-rollouts` controller binary. There is no extra pod to deploy; enabling notifications requires only creating the controller's `ConfigMap` and `Secret` in the controller namespace and adding subscription annotations to `Rollout` resources.

## Controller-Namespace Configuration Resources

The `argo-rollouts` controller watches two fixed-name resources in its own namespace (typically `argo-rollouts`):

| Resource | Kind | Purpose |
| --- | --- | --- |
| `argo-rollouts-notification-configmap` | `ConfigMap` | Defines `service.*`, `trigger.*`, `template.*`, and global `subscriptions`. |
| `argo-rollouts-notification-secret` | `Secret` | Stores sensitive tokens, webhook URLs, and passwords referenced via `$key`. |

```text
Namespace: argo-rollouts (Controller Scope)
  ├── Deployment: argo-rollouts (embeds notifications-engine)
  ├── ConfigMap:  argo-rollouts-notification-configmap
  └── Secret:     argo-rollouts-notification-secret
                        │
                        ▼ (watches across all or --namespace scoped)
Namespace: production (Workload Scope)
  └── Rollout: checkout-api
        └── annotation: notifications.argoproj.io/subscribe.on-rollout-aborted.slack: deploys
```

> [!NOTE]
> The controller expects the exact names `argo-rollouts-notification-configmap` and `argo-rollouts-notification-secret` in the namespace where the `argo-rollouts` pod runs. If you run a namespace-scoped installation (`--namespaced`), those two resources still live in the controller's namespace, while `Rollout` subscriptions live in the watched namespace.

## Minimal Working ConfigMap and Secret

Store credentials in `argo-rollouts-notification-secret` and reference them with `$<key>` inside `argo-rollouts-notification-configmap`:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: argo-rollouts-notification-secret
  namespace: argo-rollouts
type: Opaque
stringData:
  slack-token: xoxb-replace-with-bot-token
  webhook-secret: super-secret-hmac-key
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: argo-rollouts-notification-configmap
  namespace: argo-rollouts
data:
  service.slack: |
    token: $slack-token
  service.webhook.deploy-audit: |
    url: https://audit.internal.example.com/rollouts
    headers:
      - name: X-Webhook-Token
        value: $webhook-secret
  template.rollout-aborted: |
    message: |
      Rollout {{.rollout.metadata.namespace}}/{{.rollout.metadata.name}} aborted.
      Reason: {{.rollout.status.message}}
  trigger.on-rollout-aborted: |
    - when: rollout.status.abort == true
      oncePer: rollout.status.currentPodHash
      send: [rollout-aborted]
```

Verify that the controller loaded the configuration without syntax or secret-lookup errors:

```bash
kubectl logs -n argo-rollouts deployment/argo-rollouts --tail=100 | grep -i notif
```

## Subscription Scope: Per-Rollout vs Global

Argo Rollouts supports two subscription scopes, which can be combined:

1. **Per-Rollout annotations** (opt-in per service team):
   Add `notifications.argoproj.io/subscribe.<trigger>.<service>` on the `Rollout` metadata:

   ```yaml
   apiVersion: argoproj.io/v1alpha1
   kind: Rollout
   metadata:
     name: checkout-api
     namespace: production
     annotations:
       notifications.argoproj.io/subscribe.on-rollout-aborted.slack: prod-alerts
       notifications.argoproj.io/subscribe.on-rollout-aborted.deploy-audit: ""
   ```

   For webhook services that do not take a channel name, set the annotation value to an empty string `""`.

2. **Global default subscriptions** (cluster-wide baseline):
   Define `subscriptions` in `argo-rollouts-notification-configmap` so every `Rollout` matching optional `selector` labels notifies a central platform channel or audit webhook automatically:

   ```yaml
   data:
     subscriptions: |
       - recipients:
           - deploy-audit:
         triggers:
           - on-rollout-aborted
         selector: environment=production
   ```

   Global subscriptions are useful for compliance audit logs and platform-wide incident channels where individual teams should not be able to opt out by omitting an annotation.

## RBAC Requirements

Because the notification engine persists deduplication state into `Rollout.metadata.annotations` (`notified.notifications.argoproj.io/...`), the `argo-rollouts` `ClusterRole` (or `Role`) must grant `patch` and `update` permissions on `rollouts` in `argoproj.io`, plus `get`, `list`, and `watch` on `configmaps` and `secrets` in the `argo-rollouts` namespace. Standard upstream Argo Rollouts manifests include these permissions by default, but custom hardened RBAC policies that restrict the controller to `rollouts/status` only will break `oncePer` deduplication.

## Failure Modes

### Misspelled Resource Names or Missing `$secret` Keys

If `argo-rollouts-notification-configmap` is named `argo-rollouts-notifications-cm` (a common mix-up with Argo CD's naming convention), the controller starts cleanly and silently sends zero notifications. Similarly, if `$slack-token` is missing from `argo-rollouts-notification-secret`, `service.slack` fails initialization at controller startup. Always check controller logs after applying changes to either resource.

### Duplicate Notifications on Controller Restart

If the controller lacks `patch` permission on `rollouts` metadata (for example, when RBAC only permits `rollouts/status`), the `notified.notifications.argoproj.io` annotation is never saved. Every controller restart or informer resync re-evaluates `when:` as true and re-sends alerts.

### Unintended Cross-Namespace Secret Exposure

Because `argo-rollouts-notification-configmap` is cluster-wide (or controller-wide), any `Rollout` owner in any watched namespace can add a `notifications.argoproj.io/subscribe.<trigger>.<service>` annotation and route messages through the configured `service.*` credentials. Restrict webhook endpoints or Slack bot channel memberships accordingly rather than placing unrestricted admin webhooks in the shared `ConfigMap`.

For production trigger expressions, Slack Block Kit templates, and step-level events, continue to [Triggers and Slack](02-triggers-and-slack.md). For debugging delivery failures, see [Troubleshooting](03-troubleshooting.md).
