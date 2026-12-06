---
title: Build to Application Update
---

# Build to Application Update

In pull-based GitOps, the CI pipeline never runs `kubectl apply` or `helm upgrade` against a cluster. Instead, CI produces an immutable artifact—such as a container image tagged by commit SHA or digest—and updates the **desired state in Git** (or triggers an automated Git writer). Argo CD observes the new Git commit, computes the diff, and reconciles the cluster.

Deploying mutable tags like `:latest` or `:main` breaks this loop: pushing a new image to `:latest` produces no Git commit, no Argo CD diff, and no deterministic rollback target. Every deployment must reference an immutable tag or SHA-256 digest in declarative configuration.

## Pattern 1: CI-Driven GitOps Commit

The most transparent and auditable pattern splits application source repositories from deployment configuration repositories (or separates `src/` and `deploy/` paths with `[skip ci]` / path filters). After building and pushing the image, CI updates `kustomization.yaml` (or a Helm `values.yaml`) in the GitOps repo and pushes a commit or opens a pull request.

```text
[App Repo Push] -> [CI Build + Push Image (sha-9f3a2c1)]
                         |
                         v
              [Update kustomization.yaml]
                         |
                         v
             [GitOps Repo Commit / PR] --(webhook)--> [Argo CD Sync]
```

A production GitHub Actions job using `kustomize` and digest pinning looks like this:

```yaml
name: Build and Promote
on:
  push:
    branches: ["main"]
    paths: ["src/**", "Dockerfile"]

jobs:
  build-and-update:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      packages: write
    steps:
      - uses: actions/checkout@v4

      - name: Build and push container image
        id: build
        uses: docker/build-push-action@v6
        with:
          push: true
          tags: ghcr.io/example-org/orders-api:${{ github.sha }}

      - name: Checkout GitOps config repo
        uses: actions/checkout@v4
        with:
          repository: example-org/gitops-config
          token: ${{ secrets.GITOPS_BOT_TOKEN }}
          path: gitops

      - name: Pin new image digest in staging overlay
        working-directory: gitops/apps/orders-api/overlays/staging
        run: |
          IMAGE="ghcr.io/example-org/orders-api:${{ github.sha }}@${{ steps.build.outputs.digest }}"
          kustomize edit set image "ghcr.io/example-org/orders-api=${IMAGE}"

      - name: Commit and push with retry
        working-directory: gitops
        run: |
          git config user.name "gitops-bot"
          git config user.email "gitops-bot@example.com"
          git commit -am "chore(orders-api): bump staging to ${{ github.sha }}"
          for i in 1 2 3; do
            git pull --rebase origin main && git push origin main && break
            sleep 2
          done
```

> [!TIP]
> Pin both the human-readable tag and the immutable SHA-256 digest (`image:tag@sha256:...`) in `kustomization.yaml`. The tag gives engineers immediate readability in `git log`, while the digest guarantees cryptographic immutability even if a registry tag is overwritten.

## Pattern 2: Argo CD Image Updater

When managing dozens of services or tracking upstream third-party charts/images without custom CI scripts in every repo, **Argo CD Image Updater** (`argocd-image-updater`) polls container registries, selects new versions according to a policy (`semver`, `newest-build`, `digest`, `alphabetical`), and writes updates back to Git.

Always configure `write-back-method: git` in production rather than `argocd` (imperative parameter override), so Git remains the single source of truth:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: orders-api-staging
  namespace: argocd
  annotations:
    argocd-image-updater.argoproj.io/image-list: orders=ghcr.io/example-org/orders-api:~1.4
    argocd-image-updater.argoproj.io/orders.update-strategy: semver
    argocd-image-updater.argoproj.io/write-back-method: git:secret:argocd/git-creds
    argocd-image-updater.argoproj.io/git-branch: main
    argocd-image-updater.argoproj.io/write-back-target: kustomization
spec:
  project: commerce
  source:
    repoURL: https://github.com/example-org/gitops-config.git
    targetRevision: main
    path: apps/orders-api/overlays/staging
  destination:
    server: https://10.20.0.10:6443
    namespace: orders-staging
```

For production environments that require human or policy approval before rollout, set `git-branch: main:chore/image-update-{{.AppName}}` (or use `write-back-method: git` targeting a promotion branch) and let your CI/CD platform open a pull request from that branch.

## Pattern 3: OCI Helm Charts and Digest Promotion

For Helm-based applications, publishing versioned OCI Helm charts (`oci://ghcr.io/example-org/charts/orders-api`) decouples chart packaging from application deployment. CI packages and pushes the chart with `helm push`, then updates `targetRevision` in the `Application` manifest (or an `ApplicationSet` `list`/`git` file generator) in Git.

## Triggering Immediate Reconciliation

By default, Argo CD polls Git every 180 seconds. To eliminate that 3-minute lag after a CI commit lands:
- Configure a Git provider webhook pointing to `https://argocd.example.com/api/webhook` so `argocd-server` invalidates the repo cache immediately.
- Alternatively, if CI cannot reach the cluster's webhook ingress directly, run `argocd app get orders-api-staging --hard-refresh` via an OIDC-authenticated CI step with `get` RBAC only (never granting `sync` if `automated` sync is already enabled).

## Failure Modes

1. **Infinite CI commit loops**: In a monorepo where CI watches `main` and also commits image bumps to `main`, CI triggers itself endlessly. Always scope CI `paths` triggers to application source (`src/**`), or configure `paths-ignore: ["deploy/**"]` and `[skip ci]` rules.
2. **Concurrent push race conditions**: Two services finishing CI builds at the same second both fail `git push` with non-fast-forward errors. Use a `git pull --rebase && git push` retry loop or open per-service PRs with auto-merge.
3. **Registry rate limits with Image Updater**: Polling unauthenticated Docker Hub or GHCR registries every 2 minutes across 100 images exhausts pull/manifest quotas. Configure registry pull credentials via `pull-secret` annotations and tune `interval` appropriately.
4. **Lost overrides with `write-back-method: argocd`**: If Image Updater writes overrides imperatively into the `Application` spec instead of Git, an `ApplicationSet` or App of Apps parent immediately reverts the image tag on its next reconciliation cycle. Always use `write-back-method: git` when `Application`s are managed declaratively.
