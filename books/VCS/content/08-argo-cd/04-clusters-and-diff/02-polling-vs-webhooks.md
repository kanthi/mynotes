---
title: Polling vs Webhooks
---

# Polling vs Webhooks

Argo CD must detect new commits in Git before it can reconcile them to a cluster. By default, it relies on periodic polling; in production, combining webhook-driven cache invalidation with a conservative polling fallback gives both sub-second commit reaction and resilience against dropped events.

## How Git Polling Works

The `argocd-application-controller` periodically refreshes each `Application` on a timer controlled by `timeout.reconciliation` in `argocd-cm`:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: argocd-cm
  namespace: argocd
data:
  timeout.reconciliation: "180s"
  timeout.reconciliation.jitter: "60s"
```

- **`timeout.reconciliation`** defaults to `180s` (3 minutes).
- **`timeout.reconciliation.jitter`** (default `60s`) spreads refreshes randomly across the interval so hundreds of applications do not hit `argocd-repo-server` and your Git provider simultaneously.

When a poll fires, `argocd-repo-server` checks its Redis cache for the `(repoURL, revision)` pair. If cached and unexpired, it returns the cached manifests without cloning; once expired, it runs `git ls-remote` / `git fetch` and re-renders Helm or Kustomize manifests.

> [!NOTE]
> Lowering `timeout.reconciliation` to `15s` or `30s` across hundreds of applications frequently triggers GitHub/GitLab API rate limits and saturates `argocd-repo-server` CPU with repeated `helm template` and `kustomize build` invocations. Use webhooks for low latency instead of aggressive polling.

## Webhook-Driven Cache Invalidation

Argo CD exposes a `/api/webhook` endpoint on `argocd-server` that accepts push payloads from GitHub, GitLab, Bitbucket, Gitea, and Azure DevOps.

When a developer pushes a commit:

1. The Git provider sends an HTTP `POST` to `https://argocd.example.com/api/webhook`.
2. `argocd-server` verifies the HMAC signature against the configured secret in `argocd-secret`.
3. `argocd-server` identifies every `Application` matching the repository URL and branch (`targetRevision`).
4. It invalidates the Redis manifest cache for those applications and marks them for immediate refresh—bypassing the 3-minute polling timer.

### Configuring a GitHub Webhook Secret

Store the shared webhook secret in `argocd-secret` (never in plain-text Git):

```bash
kubectl -n argocd patch secret argocd-secret \
  -p '{"stringData": {"webhook.github.secret": "replace-with-strong-random-secret"}}'
```

For other providers, use the corresponding key in `argocd-secret`:
- GitLab: `webhook.gitlab.secret`
- Bitbucket Server: `webhook.bitbucketserver.secret`
- Gitea: `webhook.gitea.secret`

Test that the endpoint is reachable from your Git provider (a valid GitHub ping returns HTTP `200`):

```bash
curl -i https://argocd.example.com/api/webhook
```

## Monorepo Optimization: `manifest-generate-paths`

In a monorepo containing 50 services, a push to `apps/service-a/` triggers a webhook for the entire repository. Without path filtering, Argo CD invalidates and re-renders all 50 applications on every commit.

Annotate each `Application` with `argocd.argoproj.io/manifest-generate-paths` so Argo CD only invalidates applications whose referenced paths changed in the push payload:

```yaml
metadata:
  annotations:
    argocd.argoproj.io/manifest-generate-paths: .
```

Using `.` scopes invalidation to `spec.source.path` (and its subdirectories). If an application also depends on a shared base directory, list both paths separated by semicolons:

```yaml
metadata:
  annotations:
    argocd.argoproj.io/manifest-generate-paths: .;../shared-bases
```

## Why Polling Still Matters Alongside Webhooks

Never disable polling (`timeout.reconciliation: 0s`) unless you have an independent reconciliation trigger:

- **Dropped webhooks:** Network blips, ingress restarts, or Git provider outages drop webhook deliveries without retry.
- **OCI Helm registries and floating tags:** Helm charts pushed to OCI registries or floating Git tags (`v1-latest`) do not always emit Git push webhooks.
- **Drift recovery:** Polling ensures `argocd-application-controller` periodically re-evaluates cluster state even if a watch event was missed.

## Common Failure Modes

- **HTTP `403 Forbidden` on `/api/webhook`:** Caused by a mismatch between the secret configured in the Git provider UI and `webhook.<provider>.secret` in `argocd-secret`, or an ingress stripping the `X-Hub-Signature-256` / `X-Gitlab-Token` header.
- **Webhook ignored due to `repoURL` mismatch:** If the `Application` uses `git@github.com:org/repo.git` (SSH) while the webhook payload reports `https://github.com/org/repo`, verify Argo CD normalizes both URLs identically or standardize on HTTPS/SSH across all `Application` specs.
- **Repo-server CPU exhaustion on monorepo pushes:** Missing `manifest-generate-paths` causes every push to re-render all Helm/Kustomize apps simultaneously, causing `context deadline exceeded` errors (`--repo-server-timeout-seconds`).
