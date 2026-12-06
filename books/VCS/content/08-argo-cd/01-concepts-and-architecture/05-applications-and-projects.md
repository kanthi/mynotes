---
title: Applications and Projects
---

# Applications and Projects

Argo CD models delivery using two core Custom Resource Definitions in the `argoproj.io/v1alpha1` API group: **`Application`** (what to deploy and where) and **`AppProject`** (who is allowed to deploy what, and when). Together they separate workload configuration from multi-tenant security policy.

## The `Application` Resource

An `Application` binds a declarative source (Git path, Helm chart, or OCI bundle) to a destination cluster and namespace, along with its sync and diff behavior.

Modern Argo CD deployments (v2.6+ through 2025–2026) support **multi-source `Application` manifests** (`spec.sources`), which allow referencing an upstream Helm chart from an OCI or Helm repository while keeping environment `values.yaml` files in your own GitOps repository—eliminating the need to vendor third-party charts:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: payments-api
  namespace: argocd
  finalizers:
    - resources-finalizer.argocd.argoproj.io
spec:
  project: payments-prod
  sources:
    - repoURL: ghcr.io/acme/charts
      chart: microservice
      targetRevision: 2.4.1
      helm:
        valueFiles:
          - $values/envs/prod-eu/payments-api/values.yaml
    - repoURL: https://github.com/acme/gitops-platform.git
      targetRevision: main
      ref: values
  destination:
    name: prod-eu-01
    namespace: payments
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
    syncOptions:
      - CreateNamespace=true
      - ServerSideApply=true
    retry:
      limit: 5
      backoff:
        duration: 10s
        factor: 2
        maxDuration: 3m
  ignoreDifferences:
    - group: apps
      kind: Deployment
      jsonPointers:
        - /spec/replicas
```

Key fields in this specification:

- **`finalizers`**: Adding `resources-finalizer.argocd.argoproj.io` ensures that deleting the `Application` cascades deletion to its managed Kubernetes resources. Without it, the `Application` disappears while pods keep running.
- **`syncPolicy.automated`**: Enables `selfHeal` (reverts manual cluster edits) and `prune` (deletes resources removed from Git).
- **`ignoreDifferences`**: Prevents Argo CD from fighting an HPA or KEDA `ScaledObject` over `/spec/replicas`.

## The `AppProject` Resource

Every `Application` belongs to an `AppProject`. While Argo CD ships with a `default` project that permits any source repository, any cluster, and any resource kind (`*`), production environments should restrict workloads to team-scoped `AppProject` definitions:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AppProject
metadata:
  name: payments-prod
  namespace: argocd
spec:
  description: Production boundary for the Payments team
  sourceRepos:
    - https://github.com/acme/gitops-platform.git
    - ghcr.io/acme/charts
  destinations:
    - name: prod-eu-01
      namespace: payments
    - name: prod-eu-01
      namespace: payments-*
  clusterResourceWhitelist:
    - group: ""
      kind: Namespace
  namespaceResourceBlacklist:
    - group: ""
      kind: ResourceQuota
    - group: ""
      kind: LimitRange
  syncWindows:
    - kind: allow
      schedule: "0 8 * * 1-5"
      duration: 10h
      applications:
        - "*"
      manualSync: true
    - kind: deny
      schedule: "0 0 * * 0"
      duration: 24h
      applications:
        - "*"
```

> [!CAUTION]
> Never leave production applications in the `default` `AppProject`. If a developer has permission to create an `Application` in `default`, they can point `destination.namespace` at `kube-system` or `argocd` and escalate privileges.

## Operational Verification

Validate project constraints and inspect effective sync windows from the CLI:

```bash
# Inspect allowed sources, destinations, and active sync windows
argocd proj get payments-prod

# Verify which Applications belong to a project and their sync/health state
argocd app list --project payments-prod
```

## Failure Modes

- **Namespace Wildcard Privilege Escalation**: Setting `destinations[].namespace: "*"` inside a team `AppProject` allows that team's manifests to deploy into `kube-system` or `argocd`. Always scope destinations to explicit namespace names or team prefixes (`payments-*`).
- **Sync Window Hotfix Lockout**: Configuring a `deny` sync window without `manualSync: true` blocks both automated and emergency manual syncs during an incident. Keep `manualSync: true` on `allow` windows or use targeted `deny` windows only for planned freezes.
- **Missing `ClusterResourceWhitelist` Entries**: Deploying a Helm chart that includes a `ClusterRole` or `CustomResourceDefinition` into a restricted `AppProject` fails at sync time with `Resource ... is not permitted in project`. Explicitly whitelist required cluster-scoped kinds or separate cluster-wide CRDs into a dedicated `platform-infra` project.
