---
title: Deploying Charts and Values
---

# Deploying Charts and Values

Argo CD exposes Helm's value-layering flags directly inside `spec.source.helm`. Understanding the exact precedence order—and how to combine an upstream chart with values stored in your own Git repository—prevents silent configuration overrides.

## Value Precedence Order

When `argocd-repo-server` invokes `helm template`, it applies values in increasing order of precedence (later items override earlier ones):

1. The chart's built-in `values.yaml`.
2. `spec.source.helm.valueFiles` (applied in list order; later files override earlier ones).
3. `spec.source.helm.valuesObject` (or legacy string `values`).
4. `spec.source.helm.parameters` (equivalent to `--set` / `--set-string`).
5. `spec.source.helm.fileParameters` (equivalent to `--set-file`).

> [!IMPORTANT]
> Never set both `values` (raw YAML string) and `valuesObject` (structured YAML) in the same `helm` block. Prefer `valuesObject` on modern Argo CD: it is schema-validated as YAML, avoids multiline string indentation bugs, and diffs cleanly.

## Single-Source Deployment with `valueFiles` and `valuesObject`

When the chart and its environment overrides live in the same Git repository:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: payments-api-prod
  namespace: argocd
spec:
  project: fintech
  source:
    repoURL: https://github.com/acme/payments.git
    targetRevision: v2.4.1
    path: deploy/chart
    helm:
      releaseName: payments-api
      valueFiles:
        - values.yaml
        - environments/prod/values.yaml
      ignoreMissingValueFiles: false
      valuesObject:
        replicaCount: 4
        ingress:
          enabled: true
          hosts:
            - host: payments.acme.example.com
              paths:
                - path: /
                  pathType: Prefix
      parameters:
        - name: image.tag
          value: "sha-9f3c21a"
          forceString: true
  destination:
    server: https://kubernetes.default.svc
    namespace: payments-prod
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
    syncOptions:
      - CreateNamespace=true
      - ServerSideApply=true
```

### Key `helm` Options

- **`releaseName`:** Sets `{{ .Release.Name }}`. If omitted, Argo CD defaults it to `metadata.name` of the `Application`. Setting `releaseName` explicitly prevents resource names from changing if you rename the `Application` (for example, `payments-api-prod` vs `payments-api`).
- **`forceString: true`:** Equivalent to `--set-string`. Always enable this for git SHAs, numeric IDs, or version strings like `"0123"` or `"1.20"` so Helm does not coerce them into scientific notation or strip trailing zeros.
- **`skipCrds: true`:** Passes `--skip-crds` to `helm template`, useful when CRDs are managed by a separate cluster-wide Application.
- **`passCredentials: false`:** Controls whether repository credentials are forwarded to external dependency domains. Keep `false` unless your subcharts are hosted on the same authenticated domain.

## Multi-Source Applications: Upstream Chart + Git Values

In production, you rarely want to fork an upstream Helm chart just to store your `values-prod.yaml` in Git. Argo CD's multi-source `Application` (`spec.sources`) lets you pull the upstream chart from an OCI or HTTPS repo while reading values files from your own Git repo via a `ref`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: ingress-nginx
  namespace: argocd
spec:
  project: platform
  sources:
    # Source 1: Upstream chart
    - repoURL: https://kubernetes.github.io/ingress-nginx
      chart: ingress-nginx
      targetRevision: 4.11.3
      helm:
        releaseName: ingress-nginx
        valueFiles:
          - $gitops/clusters/prod/ingress-nginx/values.yaml
    # Source 2: Your GitOps config repo (referenced as $gitops)
    - repoURL: https://github.com/acme/cluster-config.git
      targetRevision: main
      ref: gitops
  destination:
    server: https://kubernetes.default.svc
    namespace: ingress-nginx
```

The `ref: gitops` source does not need a `path:` because it is not rendered directly; it exposes the repository root as `$gitops` to the chart source's `valueFiles`.

## Rendering Locally Before Pushing

Test the exact output Argo CD will produce by running `helm template` with the same flags, or by using the `argocd` CLI:

```bash
helm template ingress-nginx ingress-nginx/ingress-nginx \
  --version 4.11.3 \
  --namespace ingress-nginx \
  --include-crds \
  -f clusters/prod/ingress-nginx/values.yaml \
  | kubectl apply --dry-run=server -f -
```

## Failure Modes

- **Silent missing values with `ignoreMissingValueFiles: true`:** If a typo in `valueFiles` (`values-prdo.yaml`) is paired with `ignoreMissingValueFiles: true`, Argo CD silently falls back to chart defaults—potentially deploying production with `replicaCount: 1` or dev resource limits. Keep `ignoreMissingValueFiles: false` unless an `ApplicationSet` intentionally probes optional per-cluster override files.
- **Unquoted numeric strings in `parameters`:** Passing `value: "123456"` without `forceString: true` causes Helm to render an integer (`123456`), which fails Kubernetes schema validation for fields expecting strings (such as environment variable values or annotations).
- **Empty `sources` vs `source`:** An `Application` must use either `spec.source` or `spec.sources`, never both.
