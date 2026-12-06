---
title: Flux Operator on Kubernetes
---

# Flux Operator on Kubernetes

Bootstrapping Flux with the legacy `flux bootstrap` CLI couples cluster installation to imperative commands and makes multi-cluster upgrades, component customization, and lifecycle reporting cumbersome. The **Flux Operator** replaces imperative bootstrapping with a declarative Kubernetes operator model centered on `FluxInstance`, `FluxReport`, and `ResourceSet` Custom Resource Definitions (CRDs).

## From `flux bootstrap` to `FluxInstance`

With the Flux Operator installed in `flux-system`, the entire Flux control plane—controllers, version pinning, registry mirrors, sharding, and multi-tenancy flags—is reconciled from a single `FluxInstance` resource:

| Capability | `flux bootstrap` CLI | Flux Operator (`FluxInstance`) |
| :--- | :--- | :--- |
| Installation & Upgrades | Imperative CLI re-run + PR merge | Declarative `spec.distribution.version` update |
| Component Selection | Flags at bootstrap time | Declarative `spec.components` list |
| Multi-Tenancy Lockdown | Manual Kustomize patches on Deployments | Native `spec.cluster.multitenant` & `networkPolicy` |
| Fleet Health Telemetry | Scraping individual controller Pods | Aggregated `FluxReport` status CRD |
| Dynamic App Fan-Out | External generators or Helm templates | Native `ResourceSet` + `ResourceSetInputProvider` |

Install the Flux Operator via its Helm chart, pinning the exact version:

```bash
helm upgrade --install flux-operator oci://ghcr.io/controlplaneio-fluxcd/charts/flux-operator \
  --namespace flux-system \
  --create-namespace \
  --version 0.16.0 \
  --wait
```

## Declarative Control Plane with `FluxInstance`

A production `FluxInstance` pins the Flux distribution version, enables network policies, locks down multi-tenant cross-namespace references, and configures controller concurrency and sync source:

```yaml
apiVersion: fluxcd.controlplane.io/v1
kind: FluxInstance
metadata:
  name: flux
  namespace: flux-system
  annotations:
    fluxcd.controlplane.io/reconcileEvery: "1h"
spec:
  distribution:
    version: "2.5.x"
    registry: ghcr.io/fluxcd
  components:
    - source-controller
    - kustomize-controller
    - helm-controller
    - notification-controller
  cluster:
    type: kubernetes
    multitenant: true
    networkPolicy: true
    domain: cluster.local
  kustomize:
    patches:
      - target:
          kind: Deployment
          name: "(kustomize-controller|helm-controller)"
        patch: |
          - op: add
            path: /spec/template/spec/containers/0/args/-
            value: --concurrent=10
          - op: add
            path: /spec/template/spec/containers/0/args/-
            value: --requeue-dependency=5s
  sync:
    kind: GitRepository
    url: https://github.com/org/fleet-infra.git
    ref: refs/heads/main
    path: clusters/prod-us-east-1
    pullSecret: flux-git-auth
```

> [!IMPORTANT]
> Setting `spec.cluster.multitenant: true` instructs the operator to configure `--no-cross-namespace-refs=true` and `--default-service-account=default` on `kustomize-controller` and `helm-controller`. Tenant namespaces must explicitly bind a `serviceAccountName` with scoped RBAC, preventing a tenant `Kustomization` from referencing a `GitRepository` or `Secret` in `flux-system`.

## Dynamic Fan-Out with `ResourceSet`

Managing ephemeral preview environments or dozens of identical tenant stacks traditionally required external CI scripts to generate YAML directories. The Flux Operator introduces `ResourceSet` and `ResourceSetInputProvider` to fan out parameterized resources natively inside the cluster:

```yaml
apiVersion: fluxcd.controlplane.io/v1
kind: ResourceSetInputProvider
metadata:
  name: preview-prs
  namespace: apps
spec:
  type: GitHubPullRequest
  url: https://github.com/org/web-app
  secretRef:
    name: github-token
  filter:
    labels:
      - "deploy-preview"
---
apiVersion: fluxcd.controlplane.io/v1
kind: ResourceSet
metadata:
  name: web-app-previews
  namespace: apps
spec:
  inputsFrom:
    - apiVersion: fluxcd.controlplane.io/v1
      kind: ResourceSetInputProvider
      name: preview-prs
  resources:
    - apiVersion: v1
      kind: Namespace
      metadata:
        name: preview-<< inputs.id >>
    - apiVersion: helm.toolkit.fluxcd.io/v2
      kind: HelmRelease
      metadata:
        name: web-app
        namespace: preview-<< inputs.id >>
      spec:
        interval: 5m
        chartRef:
          kind: OCIRepository
          name: web-app-chart
          namespace: apps
        values:
          image:
            tag: "pr-<< inputs.id >>-<< inputs.sha >>"
          ingress:
            host: "pr-<< inputs.id >>.preview.example.com"
```

When a Pull Request with the `deploy-preview` label is closed or the label is removed, `ResourceSet` garbage-collects the corresponding `Namespace` and `HelmRelease` automatically.

## Observability via `FluxReport` and Metrics

The Flux Operator continuously aggregates controller versions, sync status, and reconciler counts into a `FluxReport` resource in `flux-system`:

```bash
kubectl -n flux-system get fluxreport flux -o yaml
```

Example status output:

```yaml
status:
  distribution:
    entitlement: oss
    managedBy: flux-operator
    status: Installed
    version: 2.5.1
  components:
    - name: source-controller
      ready: true
    - name: kustomize-controller
      ready: true
    - name: helm-controller
      ready: true
    - name: notification-controller
      ready: true
  reconcilers:
    - apiVersion: kustomize.toolkit.fluxcd.io/v1
      kind: Kustomization
      stats:
        running: 42
        failing: 0
        suspended: 1
```

For Prometheus alerting, scrape the controllers on port `8080` (`/metrics`) and alert on sustained reconciliation failures using `gotk_reconcile_condition`:

```yaml
groups:
  - name: flux-operator-alerts
    rules:
      - alert: FluxReconciliationFailing
        expr: gotk_reconcile_condition{type="Ready",status="False"} == 1
        for: 10m
        labels:
          severity: warning
        annotations:
          summary: "Flux {{ $labels.kind }} {{ $labels.namespace }}/{{ $labels.name }} failing"
```

## Scaling and Failure Modes

### Controller OOMKills on Large Monorepos

When a single `kustomize-controller` instance renders hundreds of heavy Helm/Kustomize trees concurrently, memory spikes cause OOMKills. Shard workloads across dedicated controller replicas using `spec.sharding` in `FluxInstance`:

```yaml
spec:
  sharding:
    key: sharding.fluxcd.io/key
    shards:
      - tenant-a
      - tenant-b
```

Label tenant `Kustomization` and `GitRepository` resources with `sharding.fluxcd.io/key: tenant-a` to isolate memory and CPU usage per shard.

### Stuck Finalizers During Namespace Teardown

If a namespace containing `Kustomization` or `HelmRelease` objects is deleted before its Flux controllers can strip finalizers—or if the `serviceAccountName` referenced by the `Kustomization` was already deleted—the namespace hangs in `Terminating`. Always delete Flux resources (or suspend and remove finalizers only after verifying downstream workloads) before tearing down tenant `ServiceAccount` and `Namespace` objects.

### Air-Gapped Registry Mirror Failures

If `spec.distribution.registry` points to an internal mirror that lacks one of the Flux controller images or its Cosign signature, `FluxInstance` stalls in `Progressing`. Pre-populate and verify all controller images from the target Flux release manifest before bumping `spec.distribution.version`.
