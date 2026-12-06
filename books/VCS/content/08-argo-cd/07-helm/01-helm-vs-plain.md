---
title: Helm vs Plain Resources
---

# Helm vs Plain Resources

Argo CD supports plain YAML directories, Kustomize overlays, and Helm charts equally because all three resolve to raw Kubernetes manifests before reaching the cluster. Choosing between Helm and plain manifests is a trade-off between **parameterized reuse** and **transparent diffs**.

## Side-by-Side Comparison

| Dimension | Plain YAML / Kustomize | Helm Chart (via Argo CD) |
| :--- | :--- | :--- |
| **Diff visibility in PRs** | Exact Kubernetes YAML changes appear directly in Git pull requests | PRs show `values.yaml` diffs; rendered Pod/Deployment changes are hidden until `helm template` runs |
| **Third-party software** | Requires vendoring upstream manifests or `helm template` output | Direct consumption of upstream charts (Ingress controllers, Prometheus, cert-manager) |
| **Multi-environment config** | Kustomize `overlays/` with strategic merge or JSON6902 patches | One chart with per-environment `values-dev.yaml`, `values-prod.yaml` |
| **Dry-run & linting** | `kubectl apply --dry-run=server`, `kubeconform` directly on files | Requires `helm template` + `kubeconform` / `helm lint` in CI |
| **CRDs handling** | Plain `CustomResourceDefinition` manifests applied and pruned like any resource | `crds/` directory is skipped if `skipCrds: true`, or applied without templating |
| **Rollback & audit** | `git diff` shows every changed field verbatim | `git diff` shows value changes; chart version bumps can hide breaking template rewrites |

## When to Use Helm

Use Helm in Argo CD when you are deploying:

1. **Third-party infrastructure components** (e.g., `ingress-nginx`, `kube-prometheus-stack`, `external-secrets`, `cilium`) where upstream maintains complex RBAC, webhooks, and version-specific API conditional logic.
2. **Internal platform templates** shared across dozens of microservices via an `ApplicationSet`, where teams only supply a small `values.yaml` contract (`image.tag`, `replicas`, `ingress.host`) rather than duplicating 300 lines of Deployment, Service, HPA, and PodDisruptionBudget YAML.

## When to Use Plain YAML or Kustomize

Use plain manifests or Kustomize when:

1. **You own the application and only have 1–3 environments:** Maintaining Go templates (`{{ include "..." . }}`) for a single service adds indirection without reuse value.
2. **Strict change review is required:** Security and platform teams reviewing production PRs often prefer Kustomize overlays because `git diff` shows the exact `securityContext`, `resources`, and `networkPolicy` lines changing without running a template engine.
3. **You need surgical patches on third-party charts:** Instead of forking an upstream Helm chart to add one sidecar or annotation, you can render the chart with `helm template` into a Kustomize base (or use an Argo CD multi-source `Application` / Kustomize `helmCharts` inflator) and patch it cleanly.

> [!TIP]
> If you want Helm's upstream packaging without hiding rendered YAML in PRs, add a CI check (or Renovate/GitHub Action) that runs `helm template` and posts the rendered Kubernetes diff on every pull request, or use the "rendered manifests" pattern where CI commits the expanded YAML to a deployment branch that Argo CD tracks as plain resources.

## The `crds/` Directory Trap

Helm v3 treats files inside a chart's `crds/` directory specially: `helm install` applies them once, and `helm upgrade` ignores them. Because Argo CD runs `helm template --include-crds` by default, Argo CD **does** include `crds/` in the rendered output and attempts to apply and track them like normal resources.

This causes two common failures:

- **Oversized annotation error:** Large CRDs (such as `kube-prometheus-stack` or `istio`) exceed Kubernetes' 262,144-byte `kubectl.kubernetes.io/last-applied-configuration` annotation limit when applied client-side. Fix this by enabling `ServerSideApply=true` in `syncOptions`.
- **Accidental CRD deletion:** If an Application is deleted with cascading prune enabled, Argo CD deletes the CRDs—and Kubernetes deletes every custom resource of that kind across the entire cluster. For shared cluster-wide CRDs, either set `skipCrds: true` in `spec.source.helm` and manage CRDs in a separate platform Application, or annotate CRDs with `argocd.argoproj.io/sync-options: Delete=false`.
