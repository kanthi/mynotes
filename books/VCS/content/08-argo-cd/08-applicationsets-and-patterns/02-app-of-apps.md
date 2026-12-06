---
title: App of Apps
---

# App of Apps

The **App of Apps** pattern uses a single root Argo CD `Application` whose Git source contains Kubernetes manifests for other `Application` (and optionally `AppProject`) custom resources. When Argo CD syncs the root `Application`, it creates the child `Application` objects in the `argocd` namespace; the `Application` controller then reconciles each child's own source repository and destination cluster.

Before `ApplicationSet` existed, App of Apps was the primary mechanism for bootstrapping clusters and managing multi-service fleets. It remains widely used in 2025–2026 for **cluster bootstrapping** and **heterogeneous platform stacks** where each child `Application` has distinct Helm values, sync waves, or custom manifests that benefit from explicit Git review.

## Directory Layout and Root Application

A clean App of Apps repository separates the root bootstrap chart or Kustomization from the child `Application` definitions:

```text
cluster-bootstrap/
├── root-app.yaml
└── apps/
    ├── Chart.yaml
    ├── values.yaml
    └── templates/
        ├── projects.yaml
        ├── cert-manager.yaml
        ├── external-secrets.yaml
        └── ingress-nginx.yaml
```

The root `Application` points to `apps/` and lives in the `argocd` namespace:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: cluster-bootstrap
  namespace: argocd
  finalizers:
    - resources-finalizer.argocd.argoproj.io
spec:
  project: default
  source:
    repoURL: https://github.com/example-org/cluster-bootstrap.git
    targetRevision: main
    path: apps
    helm:
      valueFiles:
        - values.yaml
  destination:
    server: https://kubernetes.default.svc
    namespace: argocd
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
```

Each template under `apps/templates/` renders a child `Application`. Using `sync-wave` annotations on the child `Application` manifests controls bootstrap ordering:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: external-secrets
  namespace: argocd
  annotations:
    argocd.argoproj.io/sync-wave: "1"
  finalizers:
    - resources-finalizer.argocd.argoproj.io
spec:
  project: platform
  source:
    repoURL: https://charts.external-secrets.io
    chart: external-secrets
    targetRevision: 0.14.4
    helm:
      valuesObject:
        installCRDs: true
  destination:
    server: https://kubernetes.default.svc
    namespace: external-secrets
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
    syncOptions:
      - CreateNamespace=true
      - ServerSideApply=true
```

Because `AppProject` resources can be placed in wave `0` (or `-1`), core infrastructure operators in wave `1`, and workload `ApplicationSet`s in wave `2`, a brand-new cluster converges from a single `kubectl apply -f root-app.yaml` command.

## Cascading Deletion and the Finalizer Trap

Argo CD child `Application` objects do not automatically delete their deployed Kubernetes resources when removed from Git unless they carry the `resources-finalizer.argocd.argoproj.io` finalizer:

- **With the finalizer**: Deleting the child `Application` (either manually or because the root app pruned it) triggers the `Application` controller to delete all workloads managed by that child before removing the `Application` CR.
- **Without the finalizer**: Removing a child `Application` from `apps/templates/` deletes only the `Application` CR in `argocd`, leaving orphaned Deployments, Services, and Ingresses running in workload namespaces.

> [!WARNING]
> Adding `resources-finalizer.argocd.argoproj.io` to both the root `Application` and every child `Application` creates a single-commit kill switch: accidentally deleting the root `Application` or emptying `apps/templates/` will cascade-delete every workload on the cluster. For production root apps, omit `prune: true` on the root `Application` or omit the finalizer on critical stateful child apps.

## App of Apps vs. ApplicationSet

Both patterns manage sets of `Application` objects, but they optimize for different operational boundaries:

| Dimension | App of Apps | ApplicationSet |
| :--- | :--- | :--- |
| Mechanism | Root `Application` renders child `Application` YAML | Controller expands generators into `Application` CRs |
| Dynamic discovery | None (requires Git commit per child) | Native (`clusters`, `git`, `pullRequest`, `scmProvider`) |
| Templating power | Full Helm / Kustomize / Jsonnet | Go `text/template` + Sprig (`goTemplate: true`) |
| Git reviewability | High: every child `Application` can be rendered via `helm template` in CI | Moderate: generated `Application`s exist only in cluster until inspected |
| Blast radius | Root `Application` with `prune: true` + finalizer can wipe children | `applicationsSync: sync` can wipe children if generator returns empty |
| Best fit | Cluster bootstrap, heterogeneous platform stack | Multi-cluster fleets, monorepo service discovery, PR previews |

In practice, many production platforms combine both: an **App of Apps** root `Application` deploys `AppProject`s, core operators, and one or more **`ApplicationSet`** resources that dynamically fan out tenant workloads across clusters.

## Security Boundaries and Failure Modes

1. **Privilege escalation through child `Application` creation**: Any user who can merge manifests into the root app's repository can create `Application` CRs in the `argocd` namespace. If the root app runs in the `default` project with unrestricted `destinations` and `sourceRepos`, a malicious or mistaken PR can deploy into any cluster and namespace. Always restrict the root `AppProject` so its `destinations` allow only `namespace: argocd` on the control-plane cluster, and restrict child `Application`s to dedicated tenant `AppProject`s.
2. **Sync-wave stalls**: A child `Application` in wave `1` only blocks wave `2` if the root `Application` waits for child health. By default, Argo CD's built-in health check for `Application` CRs was removed in modern Argo CD versions unless explicitly enabled in `argocd-cm` (`resource.customizations.health.argoproj.io_Application`). Without that custom health check, wave `1` and wave `2` child `Application`s sync concurrently.
3. **Finalizer deadlocks**: If a child `Application` targets a remote cluster that has already been decommissioned and is unreachable, the `resources-finalizer.argocd.argoproj.io` finalizer blocks deletion indefinitely. Resolve unreachable-cluster deadlocks by patching the finalizer off the `Application` CR (`kubectl patch app <name> -n argocd -p '{"metadata":{"finalizers":null}}' --type=merge`).
