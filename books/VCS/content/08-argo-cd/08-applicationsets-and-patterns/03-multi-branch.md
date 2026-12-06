---
title: Multi-Branch CI/CD
---

# Multi-Branch CI/CD

Multi-branch CI/CD in Argo CD automates ephemeral preview environments for pull requests and isolates release lines without manual `Application` management. Instead of maintaining long-lived environment branches—which accumulate merge conflicts and configuration drift—modern GitOps workflows keep permanent environments (`dev`, `staging`, `prod`) on `main` using overlays or directories, and reserve branch-driven automation for **ephemeral pull-request previews** and **versioned release branches**.

## Ephemeral Preview Environments with the Pull Request Generator

The `pullRequest` generator in `ApplicationSet` polls or receives webhooks from GitHub, GitLab, Bitbucket, or Gitea, and emits a parameter map for every open pull request matching your filters (such as a `preview` label).

Parameters exposed by the `pullRequest` generator include:
- `{{.number}}`: Pull request ID (used for deterministic namespaces and hostnames)
- `{{.branch}}` and `{{.branch_slug}}`: Source branch name and DNS-safe slug
- `{{.head_sha}}` and `{{.head_short_sha}}`: Latest commit SHA on the PR branch
- `{{.labels}}`: Labels attached to the PR

```yaml
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata:
  name: web-pr-previews
  namespace: argocd
spec:
  goTemplate: true
  goTemplateOptions: ["missingkey=error"]
  generators:
    - pullRequest:
        github:
          owner: example-org
          repo: web-app
          tokenRef:
            secretName: github-app-token
            key: token
          labels:
            - preview
        requeueAfterSeconds: 120
  template:
    metadata:
      name: "web-pr-{{.number}}"
      finalizers:
        - resources-finalizer.argocd.argoproj.io
    spec:
      project: previews
      source:
        repoURL: https://github.com/example-org/web-app.git
        targetRevision: "{{.head_sha}}"
        path: deploy/overlays/preview
        kustomize:
          images:
            - "ghcr.io/example-org/web-app={{.head_short_sha}}"
          patches:
            - target:
                kind: Ingress
                name: web-app
              patch: |-
                - op: replace
                  path: /spec/rules/0/host
                  value: "pr-{{.number}}.preview.example.com"
      destination:
        server: https://10.20.0.15:6443
        namespace: "pr-{{.number}}"
      syncPolicy:
        automated:
          prune: true
          selfHeal: true
        syncOptions:
          - CreateNamespace=true
```

### How Lifecycle Cleanup Works

1. **PR opened + `preview` label added**: `argocd-applicationset-controller` creates `Application` `web-pr-412`, targeting `head_sha` and namespace `pr-412`.
2. **New commit pushed to PR**: `head_sha` updates, updating the `Application` `targetRevision` and image tag; Argo CD syncs the new revision.
3. **PR closed, merged, or `preview` label removed**: The `pullRequest` generator stops emitting `number: 412`. Because `applicationsSync` defaults to `sync` and `web-pr-412` carries `resources-finalizer.argocd.argoproj.io`, Argo CD deletes all workloads in `pr-412` and removes the `Application`.

> [!TIP]
> Pin `targetRevision` to `{{.head_sha}}` rather than `{{.branch}}` for PR previews. Commit SHAs are immutable, ensuring Argo CD detects every push immediately and cannot drift if a branch is force-pushed.

## Branch-Per-Environment vs. Trunk-Based Promotion

Teams adopting GitOps often ask whether `dev`, `staging`, and `prod` should be separate Git branches. In production, **branch-per-environment is an anti-pattern**:

| Aspect | Branch-Per-Environment | Trunk-Based (`main` + Overlays/Folders) |
| :--- | :--- | :--- |
| Promotion | `git merge staging -> prod` | Update image tag or chart version in `envs/prod/` via PR |
| Merge conflicts | Frequent when environment-specific values diverge | Rare; each environment owns its own overlay directory |
| Auditability | `git diff` is noisy with merge commits | `git diff` shows exact config and version changes |
| Rollback | `git revert` on merge commits is error-prone | `git revert` cleanly restores the previous overlay state |

Use branches in Argo CD for **ephemeral PR previews** (`pullRequest` generator) and **parallel release tracks** (for example, `release-1.x` and `release-2.x` via the `scmProvider` generator), while keeping environment promotion on `main`.

## Webhook Acceleration and Security

Relying solely on `requeueAfterSeconds` introduces up to several minutes of delay before a new PR environment appears. Configure your Git provider to send `pull_request` events to the `ApplicationSet` controller's webhook endpoint (`/api/webhook` on the `argocd-applicationset-controller` Service, distinct from `argocd-server`'s `/api/webhook`) and store the HMAC webhook secret in `argocd-secret`.

Limit blast radius for PR previews with dedicated `AppProject` guardrails:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AppProject
metadata:
  name: previews
  namespace: argocd
spec:
  sourceRepos:
    - https://github.com/example-org/web-app.git
  destinations:
    - namespace: "pr-*"
      server: https://10.20.0.15:6443
  clusterResourceWhitelist:
    - group: ""
      kind: Namespace
```

## Failure Modes

- **Orphaned namespaces**: `CreateNamespace=true` creates `pr-412`, but Argo CD does *not* delete the `Namespace` object itself when pruning the `Application` (unless the `Namespace` manifest is managed inside Git). Use a lightweight TTL controller or CronJob to reap empty `pr-*` namespaces, or include a `Namespace` manifest with `prune: true` in the preview overlay.
- **GitHub API rate limits**: Unauthenticated or personal access tokens hit hourly limits quickly on busy monorepos. Always configure a GitHub App token (`github-app-token`) or webhook-driven refresh.
- **Unbuilt image race**: If a PR updates code and Argo CD syncs `head_short_sha` before CI finishes pushing the container image, pods enter `ImagePullBackOff`. Gate the `preview` label (or a dedicated preview branch/tag) so CI applies the `preview` label only after the image build succeeds.
