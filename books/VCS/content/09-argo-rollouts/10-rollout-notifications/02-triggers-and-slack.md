---
title: Triggers, Templates, Slack
---

# Triggers, Templates, Slack

Argo Rollouts embeds `argoproj/notifications-engine` directly inside the `argo-rollouts` controller binary. You do not deploy a separate notifications controller pod; instead, the Rollouts controller watches Rollout state transitions and evaluates triggers, templates, and service configurations stored in a dedicated ConfigMap and Secret in the controller's namespace (typically `argo-rollouts`).

## Core Resources: ConfigMap and Secret

The notification engine reads two fixed-name Kubernetes objects from the namespace where `argo-rollouts` runs:

1. `argo-rollouts-notification-secret`: Holds credentials such as Slack bot tokens, webhook bearer tokens, or SMTP passwords.
2. `argo-rollouts-notification-configmap`: Defines notification services (`service.slack`), trigger conditions (`trigger.*`), message payloads (`template.*`), and optional cluster-wide default subscriptions (`subscriptions`).

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: argo-rollouts-notification-secret
  namespace: argo-rollouts
type: Opaque
stringData:
  slack-token: "xoxb-your-bot-token-here"
```

> [!IMPORTANT]
> For Slack bot integrations, create a Slack App with the `chat:write` OAuth scope (and `chat:write.public` if you want the bot to post into public channels without an explicit `/invite`). Using a legacy incoming webhook URL works for a single fixed channel, whereas a Bot Token (`xoxb-...`) lets each Rollout target a different channel via annotations.

## Configuring the Slack Service and Triggers

Trigger conditions are written in `expr-lang` against a context containing `.rollout`. Because the controller reconciles Rollouts repeatedly while Pods start or AnalysisRuns execute, every trigger that represents a discrete lifecycle event should define `oncePer` so the engine sends at most one notification per transition.

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: argo-rollouts-notification-configmap
  namespace: argo-rollouts
data:
  service.slack: |
    token: $slack-token

  trigger.on-rollout-completed: |
    - description: Rollout finished promoting the new revision
      send: [rollout-completed]
      when: rollout.status.phase == 'Healthy' && rollout.status.stableRS == rollout.status.currentPodHash
      oncePer: rollout.status.currentPodHash

  trigger.on-rollout-paused: |
    - description: Rollout paused at a canary step or awaiting manual promotion
      send: [rollout-paused]
      when: rollout.status.phase == 'Paused'
      oncePer: rollout.status.currentPodHash + '-' + string(rollout.status.canary.currentStepIndex)

  trigger.on-rollout-aborted: |
    - description: Rollout aborted due to failed analysis or manual abort
      send: [rollout-aborted]
      when: rollout.status.phase == 'Degraded' && rollout.status.abort == true
      oncePer: rollout.status.currentPodHash

  trigger.on-analysis-run-failed: |
    - description: Background or inline AnalysisRun failed or errored
      send: [analysis-run-failed]
      when: rollout.status.phase == 'Degraded'
      oncePer: rollout.status.currentPodHash + '-' + rollout.status.phase
```

> [!WARNING]
> Always guard nested fields or choose expressions that remain valid across all rollout strategies. A Blue-Green Rollout has no `rollout.status.canary` object; referencing `rollout.status.canary.currentStepIndex` on a Blue-Green Rollout will fail expression evaluation unless guarded or separated into a canary-specific trigger.

## Writing Reusable Slack Templates

Templates use Go `text/template` syntax. For Slack, `slack.attachments` or `slack.blocks` lets you format structured cards with color-coded status bars, namespace/revision metadata, and direct links to dashboards or Argo CD.

```yaml
  template.rollout-completed: |
    message: "Rollout {{.rollout.metadata.namespace}}/{{.rollout.metadata.name}} completed (revision {{.rollout.status.currentPodHash}})."
    slack:
      attachments: |
        [{
          "color": "#18be52",
          "title": "Rollout Completed: {{.rollout.metadata.name}}",
          "fields": [
            {"title": "Namespace", "value": "{{.rollout.metadata.namespace}}", "short": true},
            {"title": "Stable RS Hash", "value": "{{.rollout.status.stableRS}}", "short": true},
            {"title": "Phase", "value": "{{.rollout.status.phase}}", "short": true}
          ]
        }]

  template.rollout-paused: |
    message: "Rollout {{.rollout.metadata.namespace}}/{{.rollout.metadata.name}} is paused."
    slack:
      attachments: |
        [{
          "color": "#f4c030",
          "title": "Rollout Paused: {{.rollout.metadata.name}}",
          "text": "Run `kubectl argo rollouts promote {{.rollout.metadata.name}} -n {{.rollout.metadata.namespace}}` to continue.",
          "fields": [
            {"title": "Namespace", "value": "{{.rollout.metadata.namespace}}", "short": true},
            {"title": "Revision Hash", "value": "{{.rollout.status.currentPodHash}}", "short": true}
          ]
        }]

  template.rollout-aborted: |
    message: "Rollout {{.rollout.metadata.namespace}}/{{.rollout.metadata.name}} aborted."
    slack:
      attachments: |
        [{
          "color": "#e96d76",
          "title": "Rollout Aborted: {{.rollout.metadata.name}}",
          "text": "{{.rollout.status.message}}",
          "fields": [
            {"title": "Namespace", "value": "{{.rollout.metadata.namespace}}", "short": true},
            {"title": "Failed Hash", "value": "{{.rollout.status.currentPodHash}}", "short": true}
          ]
        }]

  template.analysis-run-failed: |
    message: "Rollout {{.rollout.metadata.namespace}}/{{.rollout.metadata.name}} degraded."
    slack:
      attachments: |
        [{
          "color": "#e96d76",
          "title": "Rollout Degraded: {{.rollout.metadata.name}}",
          "text": "{{.rollout.status.message}}"
        }]
```

> [!TIP]
> If a Rollout uses `spec.workloadRef` instead of an inline `spec.template`, `.rollout.spec.template.spec.containers` is empty. Avoid indexing `containers` unconditionally in shared templates; either guard with `{{if .rollout.spec.template.spec.containers}}` or rely on status fields such as `currentPodHash` and `message`.

## Subscribing Rollouts to Triggers

Subscriptions connect a Rollout to one or more triggers and target channels. You can subscribe per-Rollout via annotations or globally via `subscriptions` in `argo-rollouts-notification-configmap`.

### Per-Rollout Annotations

The annotation format is `notifications.argoproj.io/subscribe.<trigger-name>.<service>: "<destination>"`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: payments-api
  namespace: production
  annotations:
    notifications.argoproj.io/subscribe.on-rollout-completed.slack: deployments-prod
    notifications.argoproj.io/subscribe.on-rollout-paused.slack: deployments-prod
    notifications.argoproj.io/subscribe.on-rollout-aborted.slack: oncall-alerts
    notifications.argoproj.io/subscribe.on-analysis-run-failed.slack: oncall-alerts
spec:
  replicas: 4
  selector:
    matchLabels:
      app: payments-api
  template:
    metadata:
      labels:
        app: payments-api
    spec:
      containers:
        - name: api
          image: ghcr.io/example/payments-api:2.4.1
  strategy:
    canary:
      steps:
        - setWeight: 20
        - pause: {}
```

### Default Cluster-Wide Subscriptions

To notify a central channel for every Rollout in the cluster without annotating each manifest, add `subscriptions` to `argo-rollouts-notification-configmap`:

```yaml
  subscriptions: |
    - recipients:
        - slack:deployments-audit
      triggers:
        - on-rollout-completed
        - on-rollout-aborted
```

## Production Failure Modes

- **Alert storms during reconciliation**: Omitting `oncePer` causes the controller to dispatch a Slack message on every reconcile loop while a Rollout stays in `Paused` or `Degraded`. Always set `oncePer` to a composite key that changes only when a new revision or step occurs.
- **Slack HTTP 429 rate limiting**: High-churn clusters with global subscriptions can hit Slack's per-channel rate limit (roughly 1 message per second per channel). Split high-frequency events (`on-rollout-step-completed`) into a dedicated channel or restrict global subscriptions to terminal states (`on-rollout-aborted`, `on-rollout-completed`).
- **Missing RBAC for annotation state**: The notification engine records delivered `oncePer` keys in the Rollout's `notifications.argoproj.io/notified` annotation. If custom RBAC denies `patch` or `update` on `rollouts`, the controller cannot persist delivery state and will repeatedly re-send notifications.
