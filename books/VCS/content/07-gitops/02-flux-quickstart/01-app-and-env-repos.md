---
title: Application and Environment Repositories in Flux
---

# Application and Environment Repositories in Flux

In a production Flux architecture, application source repositories and environment (fleet) repositories have distinct lifecycles, permissions, and Flux configurations. Application repositories hold code, Dockerfiles, and CI build pipelines; environment repositories hold the declarative `Kustomization` and `HelmRelease` manifests that Flux controllers watch and reconcile into clusters.

## Separation of Concerns in Flux

Connecting Flux directly to 50 individual application repositories forces every cluster to maintain 50 SSH/token secrets, 50 `GitRepository` polling loops, and fragmented dependency ordering. Instead, a **fleet environment repository** aggregates cluster state in one place:

- **Application repositories** build and push immutable container images (or Helm/OCI charts) to a container registry. They have no direct connection to Flux or Kubernetes clusters.
- **The fleet environment repository** is bootstrapped with `flux bootstrap` and defines what runs in each cluster (`clusters/staging/`, `clusters/prod/`), referencing images and charts by immutable tag or digest.

> [!NOTE]
> Flux also supports a **multi-tenant split** where a central `fleet-infra` repository bootstraps namespaces, RBAC, and tenant `GitRepository` pointers, while each product team owns its own `app-env` config repository scoped to its namespace via `serviceAccountName` impersonation.

## Bootstrapping the Fleet Repository

The `flux bootstrap` command installs the Flux controllers into the cluster, commits the controller manifests into `clusters/<cluster-name>/flux-system/`, and configures Flux to self-manage from that repository.

```bash
# Bootstrap a staging cluster against a GitHub fleet repository
flux bootstrap github \
  --owner=acme-org \
  --repository=fleet-infra \
  --branch=main \
  --path=clusters/staging \
  --personal=false
```

This creates the following structure in `fleet-infra`:

```text
fleet-infra/
├── clusters/
│   ├── staging/
│   │   ├── flux-system/
│   │   │   ├── gotk-components.yaml
│   │   │   ├── gotk-sync.yaml
│   │   │   └── kustomization.yaml
│   │   ├── infrastructure.yaml
│   │   └── apps.yaml
│   └── prod/
│       ├── flux-system/
│       ├── infrastructure.yaml
│       └── apps.yaml
├── infrastructure/
│   ├── base/
│   └── overlays/
└── apps/
    ├── base/
    │   └── checkout/
    │       ├── deployment.yaml
    │       ├── service.yaml
    │       └── kustomization.yaml
    └── overlays/
        ├── staging/
        │   └── checkout/
        └── prod/
            └── checkout/
```

`gotk-sync.yaml` defines the root `GitRepository` (`flux-system`) and root `Kustomization` (`flux-system`) pointing at `./clusters/staging`. Any YAML file added under `clusters/staging/` is automatically reconciled by Flux.

## Wiring Application Updates to the Environment Repo

When an application repository merges new code, the new container image must reach the environment repository. Two standard patterns handle this handoff:

### Pattern 1: CI-Driven Promotion PR (Recommended for Prod)

1. Application CI builds `ghcr.io/acme/checkout:v1.8.0` and pushes it to GHCR.
2. CI checks out `fleet-infra`, updates the image tag/digest in `apps/overlays/staging/checkout/kustomization.yaml`, and commits (or opens a PR).
3. After staging integration tests pass, CI opens a promotion PR updating `apps/overlays/prod/checkout/kustomization.yaml`.

### Pattern 2: Flux Image Automation (For Automated Dev/Staging)

Flux's `image-reflector-controller` and `image-automation-controller` watch the container registry directly and commit tag updates back to `fleet-infra` when a new image matches a semver `ImagePolicy`:

```yaml
apiVersion: image.toolkit.fluxcd.io/v1beta2
kind: ImageRepository
metadata:
  name: checkout
  namespace: flux-system
spec:
  image: ghcr.io/acme/checkout
  interval: 1m
---
apiVersion: image.toolkit.fluxcd.io/v1beta2
kind: ImagePolicy
metadata:
  name: checkout
  namespace: flux-system
spec:
  imageRepositoryRef:
    name: checkout
  policy:
    semver:
      range: ">=1.0.0 <2.0.0"
---
apiVersion: image.toolkit.fluxcd.io/v1beta2
kind: ImageUpdateAutomation
metadata:
  name: flux-system
  namespace: flux-system
spec:
  interval: 5m
  sourceRef:
    kind: GitRepository
    name: flux-system
  git:
    checkout:
      ref:
        branch: main
    commit:
      author:
        email: fluxbot@acme.internal
        name: fluxbot
      messageTemplate: "chore(staging): update {{range .Changed.Changes}}{{.NewValue}}{{end}}"
    push:
      branch: main
  update:
    path: ./apps/overlays/staging
    strategy: Setters
```

In `apps/overlays/staging/checkout/deployment.yaml`, a setter marker tells Flux which field to update:

```yaml
image: ghcr.io/acme/checkout:1.7.4 # {"$imagepolicy": "flux-system:checkout"}
```

> [!IMPORTANT]
> `ImageUpdateAutomation` requires **read-write** Git credentials on the cluster so Flux can push commits back to `fleet-infra`. If your security policy requires clusters to hold strictly read-only Git tokens, use Pattern 1 (CI-driven promotion PRs) instead of in-cluster `ImageUpdateAutomation`.

## Ordering Infrastructure and Applications with `dependsOn`

In `clusters/staging/apps.yaml`, declare `dependsOn` so Flux never attempts to deploy applications before ingress controllers, CRDs, or secret operators are healthy:

```yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: infra
  namespace: flux-system
spec:
  interval: 10m
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./infrastructure/overlays/staging
  prune: true
  wait: true
---
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: apps
  namespace: flux-system
spec:
  dependsOn:
    - name: infra
  interval: 10m
  sourceRef:
    kind: GitRepository
    name: flux-system
  path: ./apps/overlays/staging
  prune: true
```

## Failure Modes in App-and-Env Flux Setups

### Missing `gotk-sync.yaml` Exclusions or Self-Deletion

Editing `clusters/staging/flux-system/` manually to remove `gotk-sync.yaml` causes Flux to prune its own sync configuration. Never manually alter files inside `flux-system/` except via `flux bootstrap` upgrades.

### Image Automation Pushing to Protected `main`

If GitHub branch protection requires PRs on `main`, `ImageUpdateAutomation` pushing directly to `main` will fail with HTTP 403/422. Either configure `spec.git.push.branch` to push to an automation branch and trigger a PR action, or exempt the Flux GitHub App bot specifically on staging paths.

### Unpinned `flux-system` Controller Versions Across Clusters

Running `flux bootstrap` on `staging` in March and `prod` in September can leave two clusters running different Flux CRD versions (`v1beta2` vs `v1`). Pin `--version=v2.4.0` (or your target 2025–2026 release) during bootstrap and upgrade clusters in lockstep via PRs—or manage the Flux lifecycle declaratively with the Flux Operator.

> [!TIP]
> Validate your `fleet-infra` changes locally before pushing by running `flux build kustomization apps --path ./apps/overlays/staging` and piping to `kubeconform -strict`.

## Related Chapters

- [Theory: Flux is a Set of Controllers that Watch Git](00-theory.md)
- [Environment Repositories](../01-what-is-gitops/05-environment-repos.md)
- [CD with GitHub Actions](02-cd-with-actions.md)
