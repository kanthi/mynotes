---
title: Slack Notifications
---

# Slack Notifications

Argo CD ships with `argocd-notifications-controller` built in. Configuring Slack alerts requires creating a Slack App with bot token permissions, storing the token in `argocd-notifications-secret`, defining triggers and message templates in `argocd-notifications-cm`, and subscribing `Application` resources via annotations or global defaults.

## Step 1: Create the Slack App and Secret

In the Slack API console, create an app for your workspace and grant the **`chat:write`** Bot Token Scope (add `chat:write.customize` if you want custom username/icon overrides). Install the app to your workspace, copy the Bot User OAuth Token (`xoxb-...`), and invite the bot to every target channel (`/invite @ArgoCD`).

Store the token in `argocd-notifications-secret` inside the `argocd` namespace:

```bash
kubectl -n argocd patch secret argocd-notifications-secret \
  --type merge \
  -p '{"stringData":{"slack-token":"xoxb-your-bot-token"}}'
```

## Step 2: Configure Service, Triggers, and Templates

All notification logic lives in the `argocd-notifications-cm` ConfigMap. The example below defines:
- `service.slack`: References `$slack-token` from `argocd-notifications-secret`.
- `context`: Sets `argocdUrl` so every Slack message links directly to the Application in the UI.
- `trigger.on-deployed`: Fires once per revision when a sync succeeds and the app is `Healthy`.
- `trigger.on-sync-failed`: Fires once per failed operation revision.
- `trigger.on-health-degraded`: Fires once per degraded transition.

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: argocd-notifications-cm
  namespace: argocd
data:
  context: |
    argocdUrl: https://argocd.example.com
  service.slack: |
    token: $slack-token
  subscriptions: |
    - recipients:
        - slack:argocd-alerts
      triggers:
        - on-sync-failed
        - on-health-degraded
  trigger.on-deployed: |
    - description: Application is synced and healthy
      oncePer: app.status.operationState.syncResult.revision
      send:
        - app-deployed
      when: app.status.operationState.phase in ['Succeeded'] and app.status.health.status == 'Healthy'
  trigger.on-sync-failed: |
    - description: Application syncing has failed
      oncePer: app.status.operationState.syncResult.revision
      send:
        - app-sync-failed
      when: app.status.operationState.phase in ['Error', 'Failed']
  trigger.on-health-degraded: |
    - description: Application has degraded
      oncePer: app.status.health.status
      send:
        - app-health-degraded
      when: app.status.health.status == 'Degraded'
  template.app-deployed: |
    slack:
      attachments: |
        [{
          "color": "#18be52",
          "title": "{{.app.metadata.name}} deployed",
          "title_link": "{{.context.argocdUrl}}/applications/{{.app.metadata.name}}",
          "fields": [
            {"title": "Revision", "value": "{{.app.status.sync.revision | trunc 7}}", "short": true},
            {"title": "Namespace", "value": "{{.app.spec.destination.namespace}}", "short": true}
          ]
        }]
  template.app-sync-failed: |
    slack:
      attachments: |
        [{
          "color": "#E96D76",
          "title": "Sync failed: {{.app.metadata.name}}",
          "title_link": "{{.context.argocdUrl}}/applications/{{.app.metadata.name}}?operation=true",
          "text": "{{.app.status.operationState.message}}"
        }]
  template.app-health-degraded: |
    slack:
      attachments: |
        [{
          "color": "#f4c030",
          "title": "Health degraded: {{.app.metadata.name}}",
          "title_link": "{{.context.argocdUrl}}/applications/{{.app.metadata.name}}",
          "text": "Status: {{.app.status.health.status}}"
        }]
```

Apply the ConfigMap:

```bash
kubectl apply -f argocd-notifications-cm.yaml
```

> [!NOTE]
> The `subscriptions` key in `argocd-notifications-cm` acts as a global default for all Applications—ideal for sending `on-sync-failed` and `on-health-degraded` to a central platform channel without editing every `Application` manifest.

## Step 3: Subscribe Individual Applications

Teams can route deployment notifications for specific services to their own Slack channels using `Application` annotations (or inside an `ApplicationSet` `template.metadata.annotations`):

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: checkout-prod
  namespace: argocd
  annotations:
    notifications.argoproj.io/subscribe.on-deployed.slack: team-checkout-releases
    notifications.argoproj.io/subscribe.on-sync-failed.slack: team-checkout-alerts
```

To subscribe to multiple channels from one annotation, separate channel names with semicolons (`team-checkout;ops-releases`).

## Step 4: Test and Verify

Validate templates and send a test notification without waiting for a real deployment failure:

```bash
argocd admin notifications template notify app-deployed checkout-prod \
  --recipient slack:team-checkout-releases \
  --config-map argocd-notifications-cm \
  --secret argocd-notifications-secret
```

Inspect controller logs if messages do not arrive:

```bash
kubectl logs -n argocd deploy/argocd-notifications-controller --tail=100
```

## Failure Modes

- **`not_in_channel` Slack API error**: Slack bots cannot post to private channels (and some workspace-restricted public channels) until explicitly invited with `/invite @<bot-name>`.
- **Repeated Slack spam every 3 minutes**: Caused by omitting `oncePer` on a trigger. Always set `oncePer` to an immutable operation/revision identifier or state transition field.
- **`nil pointer` template errors**: Referencing `.app.status.operationState.syncResult.revision` when an Application has never synced can fail template evaluation. Check `argocd-notifications-controller` logs for `failed to execute template` errors and guard optional fields when writing custom templates.
- **Lost notification state on `Application` recreation**: `argocd-notifications-controller` tracks sent notifications in `metadata.annotations` (`notified.notifications.argoproj.io`) on the `Application` CR. Deleting and recreating the `Application` resets this annotation and re-triggers active conditions.
