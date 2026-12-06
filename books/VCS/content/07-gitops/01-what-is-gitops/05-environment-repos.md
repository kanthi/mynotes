---
title: Environment Repositories
---

# Environment Repositories

Separating application source code from environment deployment manifests prevents CI build loops, isolates blast radius, and gives platform teams a single place to audit what is running in every cluster. An environment repository—often called a config repo or fleet repo—contains the declarative desired state for one or more target environments without mixing in application business logic or test suites.

## Why Separate Application and Environment Repositories

Keeping Kubernetes manifests in the same repository as application code works for a single service on a single cluster, but breaks down quickly in multi-service, multi-environment production systems:

- **Eliminating CI commit loops**: When CI updates an image tag inside the same repository it builds from, every deployment commit risks re-triggering the build pipeline unless fragile `[skip ci]` commit filters are maintained.
- **Independent RBAC and approval gates**: Developers need rapid merge access to application code; production environment changes require stricter branch protection, CODEOWNERS approvals, and policy checks.
- **Cross-service composition**: Production environments combine dozens of microservices, ingress controllers, cert-manager issuers, network policies, and observability agents that have no natural home inside a single app repo.
- **Clean audit trail**: `git log` on an environment repository records only state transitions in live infrastructure—never unit test fixes, README edits, or refactors.

## Repository Topologies: Monorepo vs. Polyrepo

Teams choose between three primary environment repository layouts depending on organizational boundaries and compliance requirements.

| Topology | Structure | Best For | Trade-offs |
| :--- | :--- | :--- | :--- |
| **Single Fleet Monorepo** | One repo with `clusters/{dev,staging,prod}` | Platform teams managing shared clusters and unified policies | Requires strict CODEOWNERS and path-based CI checks to avoid contention |
| **Repo per Environment** | Separate `env-dev`, `env-staging`, `env-prod` repos | Strict regulatory isolation where prod access is legally separated | Promotion requires cross-repo PR automation; harder to diff envs locally |
| **Repo per Tenant / Team** | Platform repo + one config repo per product team | Large multi-tenant platforms with autonomous product squads | Requires tenant onboarding automation and namespace RBAC boundaries |

> [!NOTE]
> In 2025–2026 production Kubernetes platforms, a **fleet monorepo** paired with Kustomize overlays or Helm values per environment is the most common starting point. Split into per-tenant repositories only when team count or compliance boundaries create merge-queue contention or require isolated Git permissions.

## Designing a Production Fleet Repository Layout

A well-structured environment repository separates reusable base definitions from cluster-specific overlays and platform infrastructure.

```text
platform-fleet/
├── apps/
│   ├── base/
│   │   └── payments/
│   │       ├── deployment.yaml
│   │       ├── service.yaml
│   │       └── kustomization.yaml
│   └── overlays/
│       ├── staging/
│       │   ├── kustomization.yaml
│       │   └── patch-replicas.yaml
│       └── prod/
│           ├── kustomization.yaml
│           └── patch-replicas.yaml
├── infrastructure/
│   ├── controllers/
│   │   ├── ingress-nginx/
│   │   └── cert-manager/
│   └── configs/
│       ├── cluster-issuers/
│       └── network-policies/
└── clusters/
    ├── staging-us-east/
    │   ├── flux-system/
    │   ├── infrastructure.yaml
    │   └── apps.yaml
    └── prod-us-east/
        ├── flux-system/
        ├── infrastructure.yaml
        └── apps.yaml
```

### Key Structural Rules

1. **Cluster entrypoints live under `clusters/<cluster-name>/`**: Each cluster's GitOps controller watches only its own entrypoint directory. Staging never reconciles production manifests.
2. **Infrastructure precedes applications**: Use dependency ordering (`dependsOn` in Flux `Kustomization` or sync waves in Argo CD) so CRDs, ingress controllers, and secret operators are healthy before application workloads reconcile.
3. **Configuration lives in overlays, not duplicated bases**: Keep `apps/base/` dry and override only environment-specific parameters (replica counts, resource requests, hostnames, image digests) in `overlays/<env>/`.

## Promotion Workflows Between Environments

Changes flow from `dev` to `staging` to `prod` by updating manifest references in the environment repository, never by rebuilding binaries.

```bash
# Example: promoting a verified image digest from staging to prod via Kustomize
cd apps/overlays/prod
kustomize edit set image ghcr.io/acme/payments=ghcr.io/acme/payments:v2.14.3@sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08
git commit -am "prod(payments): promote v2.14.3 from staging"
```

In automated pipelines, tools such as Kargo, Flux Image Automation, or a GitHub Action open a pull request modifying `apps/overlays/prod/kustomization.yaml` only after staging health checks and integration tests pass.

> [!CAUTION]
> Never store plaintext secrets in an environment repository. Even in private repositories, Git history retains every committed secret forever. Encrypt secrets with SOPS + KMS/age before committing, or store only `ExternalSecret` references that fetch secret values at runtime from Vault, AWS Secrets Manager, or GCP Secret Manager.

## Failure Modes in Environment Repositories

### Copy-Paste Drift Across Environment Directories

When teams duplicate full YAML manifests into `dev/` and `prod/` instead of sharing a base, security patches (such as `securityContext.runAsNonRoot: true` or resource limits) get applied to staging and forgotten in production. Enforce shared bases with Kustomize or Helm charts plus CI policy checks (`kyverno test` or `conftest`) on every PR.

### Branch-Per-Environment Anti-Pattern

Using `dev`, `staging`, and `prod` Git branches inside one repository instead of directories on `main` creates long-lived diverging branches. Merging `staging` into `prod` repeatedly causes merge conflicts on environment-specific hostnames and replica counts, and makes `git diff` between environments noisy. Keep a single `main` branch and model environments as directories.

### Unbounded Blast Radius from Shared Bases

Editing a file in `apps/base/` affects every environment that references it simultaneously. Always test base changes against non-production clusters first, or pin production overlays to versioned Helm chart releases or immutable OCI-packaged bases so production only adopts base changes via explicit promotion PRs.

## Related Chapters

- [Trunk vs Pull Requests](06-trunk-vs-prs.md)
- [Push vs. Pull Deployment Models](04-push-vs-pull.md)
- [Application and Environment Repositories in Flux](../02-flux-quickstart/01-app-and-env-repos.md)
