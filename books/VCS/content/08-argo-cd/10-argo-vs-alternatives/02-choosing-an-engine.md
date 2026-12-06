---
title: Choosing a GitOps Engine
---

# Choosing a GitOps Engine

Selecting a GitOps engine is an architectural commitment that shapes how developers debug deployments, how platform teams isolate tenants, and how clusters scale. Because migrating hundreds of `Application` or `Kustomization` definitions later incurs high operational cost, the decision should be driven by measurable organizational and infrastructure constraints rather than feature checklists.

## Decision Matrix by Organizational Profile

Use the following criteria to match your environment to the right engine:

| Primary Constraint | Recommended Engine | Rationale |
| :--- | :--- | :--- |
| **Developer self-service UI & SSO needed** | **Argo CD** | Built-in web UI, OIDC/SAML RBAC, live diffing, and log access without granting `kubectl` |
| **Strict per-cluster credential isolation** | **Flux** | Pull-only per cluster; no central hub holding admin tokens for all production clusters |
| **Heavy Helm usage (hooks, `lookup`, rollbacks)** | **Flux** | `helm-controller` uses the native Helm SDK with built-in remediation and drift detection |
| **Cross-component dependency graphs** | **Flux** | First-class `dependsOn` and health-gated `wait: true` across `Kustomization`s and `HelmRelease`s |
| **Centralized fleet templating across 10–100 clusters** | **Argo CD** | `ApplicationSet` generators (Cluster, Matrix, Pull Request, Git) simplify dynamic fleet rollouts |
| **1,000+ edge or disconnected clusters** | **Rancher Fleet** or **Flux** | Avoids hub-controller Informer memory exhaustion across thousands of remote API servers |
| **Air-gapped immutable bundles** | **Carvel `kapp-controller`** or **Flux OCI** | `imgpkg` / `OCIRepository` packages manifests and images into signed, portable OCI artifacts |

## Evaluating Operational Costs

Every GitOps engine introduces its own operational surface area. Factor these day-2 costs into your selection:

### Control-Plane Footprint and Scaling

- **Argo CD** requires tuning multiple components (`argocd-application-controller`, `argocd-repo-server`, `argocd-server`, `argocd-redis`). At scale (>1,000 `Application`s or >50 clusters), you must shard `application-controller` replicas, increase `repo-server` parallelism, and configure Redis HA.
- **Flux** runs four lightweight Go controllers (`source-controller`, `kustomize-controller`, `helm-controller`, `notification-controller`) with no external database or Redis dependency. Scaling typically means vertical memory tuning for `kustomize-controller` or sharding by label selector.

### Blast Radius of a Hub Compromise

In a hub-and-spoke Argo CD topology, a compromise of the management cluster or an overly permissive `ApplicationSet` PR can affect every connected production cluster simultaneously. Mitigating this requires:

- Scoping Argo CD cluster `Secret`s to least-privilege `ServiceAccount`s rather than `cluster-admin`.
- Enabling **App-of-Apps / ApplicationSet progressive syncs** so a bad template change fails on `dev`/`staging` before reaching `prod`.
- Considering **per-cluster Argo CD** (one Argo CD instance per cluster, managed via Terraform or a bootstrap chart) when strict tenant or compliance isolation outweighs centralized UI convenience.

> [!IMPORTANT]
> If your compliance posture prohibits a central management cluster from holding write credentials to production clusters, deploy **Flux** locally on each cluster or run **per-cluster Argo CD** instances rather than a central hub.

## Proof-of-Concept Checklist

Before committing to an engine in production, validate it against five concrete scenarios in a staging cluster:

1. **Drift and self-healing**: Manually `kubectl edit` a managed `Deployment` (`replicas` or `env`) and measure time-to-remediation and alert latency.
2. **HPA / webhook coexistence**: Deploy a `Deployment` with a `HorizontalPodAutoscaler` and confirm the engine does not fight HPA over `spec.replicas` (verify Server-Side Apply or `ignoreDifferences`).
3. **Secret management integration**: Test your chosen secret workflow (External Secrets Operator, Sealed Secrets, or SOPS/age) end-to-end without plaintext secrets in Git.
4. **Broken manifest resilience**: Push a malformed YAML or invalid Helm value and verify that existing healthy workloads remain untouched while alerts fire immediately.
5. **Disaster recovery**: Delete the GitOps namespace or simulate a cluster rebuild and time how long it takes to bootstrap the engine and converge all workloads from an empty cluster.

## Coexistence and Migration Paths

You do not need to lock every layer into a single tool if responsibilities are cleanly separated by cluster or namespace:

- **Bootstrap split**: Some teams use **Flux** or **Terraform** to bootstrap cluster add-ons (CNI, CSI, cert-manager, External Secrets, and Argo CD itself), while giving application teams **Argo CD** for day-to-day microservice deployments.
- **Migrating Argo CD to Flux (or vice versa)**: Avoid running both controllers against the same namespace. Migrate one `Application` at a time:
  1. Delete the Argo CD `Application` with `--cascade=false` (retaining live Kubernetes workloads).
  2. Create the equivalent Flux `Kustomization` or `HelmRelease` pointing to the same manifests with `prune: false` initially.
  3. Verify `Ready: True` and zero unexpected diffs, then enable `prune: true`.

```bash
# Non-destructive detachment of an Argo CD Application before handing ownership to another controller
argocd app delete payments-prod --cascade=false
```

> [!CAUTION]
> Never run `argocd app delete` without `--cascade=false` (or removing the `resources-finalizer.argocd.argoproj.io` finalizer) during a migration—doing so deletes all live Kubernetes resources belonging to that `Application`.
