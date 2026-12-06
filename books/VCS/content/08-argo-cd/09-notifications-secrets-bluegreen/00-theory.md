---
title: Theory
---

# Theory: Notifications Observe the Loop; Secrets Must Not Live as Plain Desired State

Argo CD's reconciliation loop is continuous and asynchronous: controllers compare desired Git state against live cluster state every few minutes, apply changes, and update `Application` status fields. Two operational requirements emerge immediately in production—**observing state transitions** without polling the UI, and **supplying runtime credentials** without exposing plaintext secrets in Git.

## Observing the Loop: Edge-Triggered Notifications

`argocd-notifications-controller` runs alongside the application controller and watches `Application` custom resources for status transitions. Rather than coupling alerting logic into sync hooks (which run inside target clusters and fail if a sync never starts), notifications act as an **out-of-band observer** of the `Application` status object:

```text
Git / Cluster Event
       |
       v
argocd-application-controller
       | updates Application.status
       v
+-----------------------------------+
| Application CR                    |
|  - status.sync.status             |
|  - status.health.status           |
|  - status.operationState.phase    |
+-----------------------------------+
       | watched by
       v
argocd-notifications-controller
       | evaluates Trigger (when + oncePer)
       v
Renders Template -> Dispatches to Service (Slack, PagerDuty, Webhook)
```

Three primitives govern every notification:
1. **Service**: The transport adapter and credentials (Slack Bot token, SMTP, Webhook, PagerDuty).
2. **Trigger**: A boolean expression (`when`) evaluated against `.app` fields, paired with an idempotency key (`oncePer`) that prevents alert storms across repeated 3-minute reconciliation ticks.
3. **Template**: A Go template formatting the message payload, including deep links, commit metadata, and sync diffs.

Because `argocd-application-controller` updates `Application.status` on every refresh, a trigger without `oncePer` (for example, `when: app.status.health.status == 'Degraded'`) fires repeatedly on every refresh cycle until the app recovers. Setting `oncePer: app.status.operationState.syncResult.revision` (or `app.status.health.status`) turns a level-triggered condition into an **edge-triggered** notification.

## Secrets in Declarative GitOps

Git is designed to be an immutable, widely cloned, human-readable audit log. Storing a plain Kubernetes `Secret` (`kind: Secret`, `data:` base64-encoded) in Git violates confidentiality permanently:
- Base64 is encoding, not encryption; anyone with read access to the repo or CI logs can decode it.
- Deleting the file in a later commit does not remove it from Git history, forks, or local clones.
- Argo CD's `argocd-repo-server` renders and caches manifests; plaintext secrets in Git end up in repo-server caches and diff previews.

Production GitOps solves this by ensuring **plaintext secret values never enter Git**, using one of two architectural models:

| Model | What Lives in Git | Where Decryption / Fetch Happens | Examples |
| :--- | :--- | :--- | :--- |
| **External Reference** | Pointer CR (`ExternalSecret` or `SecretProviderClass`) naming a remote key path | In-cluster operator authenticates via Workload Identity / IRSA / Vault Auth and materializes a Kubernetes `Secret` | External Secrets Operator (ESO), Secrets Store CSI Driver |
| **Encrypted-at-Rest** | Ciphertext (`SealedSecret` or SOPS-encrypted YAML) | In-cluster controller (`sealed-secrets`) or `argocd-repo-server` CMP/KSOPS plugin decrypts using cluster KMS/age key | SOPS + `age`/KMS (KSOPS), Bitnami Sealed Secrets |

> [!IMPORTANT]
> In the **External Reference** model, Argo CD never sees the secret material at all. Argo CD syncs only the `ExternalSecret` custom resource; the External Secrets Operator fetches the credential directly from AWS Secrets Manager, HashiCorp Vault, GCP Secret Manager, or Azure Key Vault and writes the native Kubernetes `Secret` in the target namespace.

## Failure Modes at the Boundary

1. **Notification storms during controller restarts**: If `argocd-notifications-controller` loses its annotation state (`notified.notifications.argoproj.io/...` on the `Application` CR) or `oncePer` is omitted, every degraded application re-alerts simultaneously.
2. **RBAC exposure of `argocd-notifications-secret`**: Service tokens (Slack, webhooks) live in `argocd-notifications-secret` inside the `argocd` namespace. Restrict `secrets` read access in `argocd` to cluster administrators only.
3. **Accidental pruning of materialized secrets**: If an `ExternalSecret` creates a `Secret` named `db-creds` in namespace `payments`, and someone *also* commits a placeholder `Secret` named `db-creds` in Git, Argo CD and ESO will fight over ownership or prune the secret. Never commit both a Kubernetes `Secret` and an `ExternalSecret` targeting the same `Secret` name.
4. **Repo-server memory exhaustion with inline decryption**: Using `argocd-repo-server` plugins (like KSOPS) decrypts secrets during manifest generation, meaning `argocd-repo-server` holds plaintext manifests in memory/Redis cache. Prefer External Secrets Operator when a cloud KMS or Vault is available so secret material stays out of Argo CD's cache entirely.
