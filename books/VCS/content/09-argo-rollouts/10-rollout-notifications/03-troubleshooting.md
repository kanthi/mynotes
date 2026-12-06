---
title: Troubleshooting Notifications
---

# Troubleshooting Notifications

When an Argo Rollouts notification fails to arrive, the failure sits in one of five stages: configuration loading, subscription matching, trigger evaluation, template rendering, or external service delivery. Diagnosing the exact stage takes under two minutes if you inspect the controller logs alongside the Rollout's annotations.

## Tracing the Five Notification Stages

The notification engine runs inside the `argo-rollouts` controller pod. Start by inspecting its logs and verifying the ConfigMap and Secret exist in the exact namespace where the controller runs.

```bash
# 1. Verify the controller namespace and exact resource names
kubectl get configmap argo-rollouts-notification-configmap -n argo-rollouts
kubectl get secret argo-rollouts-notification-secret -n argo-rollouts

# 2. Stream controller logs filtered for notification activity
kubectl logs -n argo-rollouts deploy/argo-rollouts --tail=200 | grep -iE "notifi|trigger|template|slack|webhook"
```

Next, inspect the target Rollout's annotations to confirm both the subscription key and the engine's delivery-state annotation:

```bash
kubectl get rollout payments-api -n production -o jsonpath='{.metadata.annotations}' | jq .
```

Look for two distinct annotation prefixes:

- `notifications.argoproj.io/subscribe.<trigger>.<service>`: Your configured subscription.
- `notifications.argoproj.io/notified`: JSON-encoded state written by `notifications-engine` recording which `(trigger, template, destination, oncePer)` tuples have already fired.

> [!NOTE]
> If `notifications.argoproj.io/notified` already contains an entry for your current `currentPodHash`, the engine will not fire again for that revision even if you edit the template. That is expected deduplication behavior, not a bug.

## Common Failure Modes and Fixes

### 1. Silent No-Op (Nothing in Logs, No Annotation Written)

**Symptoms:** Rollout transitions to `Paused` or `Healthy`, but no notification is sent and no error appears in controller logs.

**Causes and Fixes:**

- **Mismatched ConfigMap/Secret name or namespace:** The controller watches only `argo-rollouts-notification-configmap` and `argo-rollouts-notification-secret` in its own namespace. If Helm or Kustomize added a name prefix or deployed them into the application namespace instead of `argo-rollouts`, the engine silently treats notifications as unconfigured.
- **Typo in trigger or service name in annotation:** `notifications.argoproj.io/subscribe.on-rollout-complete.slack` will not match `trigger.on-rollout-completed`. Compare the exact suffix after `trigger.` in the ConfigMap against the annotation key.
- **Namespace-scoped controller:** If `argo-rollouts` is started with `--namespaced`, it ignores Rollouts outside its watched namespace.

### 2. Trigger Expression Evaluation Errors

**Symptoms:** Controller logs report `Failed to evaluate trigger` or `cannot fetch ... from <nil>`.

**Cause:** An `expr-lang` condition references a nested field that is `nil` in the current Rollout strategy or phase. For example, accessing `rollout.status.canary.currentStepIndex` on a Blue-Green Rollout or before `status.canary` is populated causes evaluation to fail.

**Fix:** Guard optional fields in the `when` and `oncePer` expressions:

```yaml
  trigger.on-canary-paused: |
    - description: Canary Rollout paused at a step
      send: [rollout-paused]
      when: rollout.spec.strategy.canary != nil && rollout.status.phase == 'Paused'
      oncePer: rollout.status.currentPodHash + '-' + string(rollout.status.canary.currentStepIndex)
```

### 3. Template Rendering Panics or Nil-Pointer Errors

**Symptoms:** Controller logs show `error executing template` or `nil pointer evaluating interface {}.image`.

**Cause:** Templates using Go `text/template` assume fields exist that are absent in certain Rollout configurations—most commonly indexing `.rollout.spec.template.spec.containers` when the Rollout uses `spec.workloadRef`, or reading `.rollout.status.message` when no message is set.

**Fix:** Guard container lookups and provide defaults:

```yaml
  template.rollout-aborted: |
    message: >-
      Rollout {{.rollout.metadata.namespace}}/{{.rollout.metadata.name}} aborted
      {{if .rollout.status.message}}: {{.rollout.status.message}}{{end}}
```

### 4. Slack API and Webhook Delivery Failures

**Symptoms:** Trigger evaluates and template renders, but logs report HTTP `401`, `403`, `404`, or TLS errors.

| Error in Controller Logs | Root Cause | Resolution |
| :--- | :--- | :--- |
| `invalid_auth` / `token_revoked` | Wrong Secret key or expired Slack Bot Token | Verify `slack-token` key in `argo-rollouts-notification-secret` matches `$slack-token` in `service.slack` |
| `channel_not_found` | Channel name misspelled or private channel lacks bot membership | Invite the Slack app (`/invite @argo-rollouts`) to private channels or use the channel ID (`C0123456789`) |
| `not_in_channel` | Bot lacks `chat:write.public` scope for public channels | Add `chat:write.public` OAuth scope and reinstall the Slack app to the workspace |
| `x509: certificate signed by unknown authority` | Internal webhook receiver uses a private CA | Configure `insecureSkipVerify: true` only for non-production, or mount the corporate CA bundle into the `argo-rollouts` deployment |

> [!WARNING]
> Never enable `insecureSkipVerify: true` on `service.webhook` in production clusters. Mount the internal CA certificate via `volumeMounts` into `/etc/ssl/certs/` on the `argo-rollouts` controller Deployment instead.

### 5. `oncePer` Blocks Re-Testing After Config Changes

**Symptoms:** You fixed a Slack template or channel name, re-applied the ConfigMap, and want to verify delivery without pushing a new container image.

**Fix:** Remove the `notifications.argoproj.io/notified` annotation from the Rollout (or delete only the stale key) to force the engine to re-evaluate the trigger on the next reconciliation:

```bash
kubectl annotate rollout payments-api -n production notifications.argoproj.io/notified-
```

> [!CAUTION]
> Removing `notifications.argoproj.io/notified` in production causes every currently satisfied trigger on that Rollout (such as `on-rollout-completed`) to fire immediately. Test template and trigger changes against a staging Rollout or a temporary webhook receiver first.

## Verifying Templates Without Waiting for Slack

When debugging complex JSON payloads for Slack Block Kit or custom webhooks, point a temporary `service.webhook.debug` entry at an in-cluster echo pod or `httpbin` service before wiring production channels:

```yaml
  service.webhook.debug: |
    url: http://http-echo.monitoring.svc.cluster.local:8080/notify
    headers:
      - name: Content-Type
        value: application/json
```

Inspecting the echo pod's stdout confirms the exact rendered JSON payload, headers, and trigger timing without hitting external rate limits.
