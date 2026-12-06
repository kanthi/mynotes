---
title: Charts and Repositories
---

# Charts and Repositories

Argo CD fetches Helm charts from three repository types: **Git repositories** (charts stored as source directories), **HTTP/HTTPS Helm chart repositories** (`index.yaml` + `.tgz` archives), and **OCI registries** (charts pushed as OCI artifacts to `ghcr.io`, ECR, GAR, or Harbor).

## 1. Charts Stored in Git

When a chart lives inside a Git repository, `spec.source` points to `repoURL`, `targetRevision`, and `path` (the directory containing `Chart.yaml`):

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: my-service
  namespace: argocd
spec:
  project: default
  source:
    repoURL: https://github.com/acme/platform-charts.git
    targetRevision: main
    path: charts/my-service
  destination:
    server: https://kubernetes.default.svc
    namespace: my-service
```

Argo CD detects Helm automatically whenever `Chart.yaml` exists in `path`.

### Handling Subchart Dependencies in Git

If `Chart.yaml` declares remote `dependencies:` (for example, `postgresql` or `redis`), `argocd-repo-server` runs `helm dependency build` when `charts/` does not already contain the `.tgz` archives. This requires `repo-server` to have network access to every upstream chart repository—and any upstream outage breaks your sync.

For production reliability, vendor dependencies into Git (`helm dependency update` and commit `Chart.lock` plus `charts/*.tgz`) or mirror them to an internal OCI registry.

## 2. HTTP/HTTPS Helm Repositories

Classic Helm repositories serve an `index.yaml` catalog over HTTPS. In an `Application`, replace `path:` with `chart:` and pin `targetRevision:` to a specific chart SemVer (or range, though exact versions are strongly preferred for reproducibility):

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: ingress-nginx
  namespace: argocd
spec:
  project: platform
  source:
    repoURL: https://kubernetes.github.io/ingress-nginx
    chart: ingress-nginx
    targetRevision: 4.11.3
  destination:
    server: https://kubernetes.default.svc
    namespace: ingress-nginx
```

For private HTTP Helm repositories, register credentials declaratively as a Secret labeled `argocd.argoproj.io/secret-type: repository` in the `argocd` namespace:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: private-helm-repo
  namespace: argocd
  labels:
    argocd.argoproj.io/secret-type: repository
type: Opaque
stringData:
  type: helm
  name: internal-charts
  url: https://charts.internal.example.com
  username: argocd-reader
  password: "<token-or-password>"
```

## 3. OCI Registries (2025–2026 Standard)

Modern chart distribution uses OCI registries (`oci://` URLs without the scheme in `repoURL` when registering, or `enableOCI: "true"`). OCI eliminates `index.yaml` scaling bottlenecks and integrates directly with container registry IAM, vulnerability scanning, and Cosign signatures.

Register an OCI repository Secret with `enableOCI: "true"`:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: ghcr-oci-charts
  namespace: argocd
  labels:
    argocd.argoproj.io/secret-type: repository
type: Opaque
stringData:
  type: helm
  name: ghcr-charts
  url: ghcr.io/acme/charts
  enableOCI: "true"
  username: acme-bot
  password: "<github-pat-or-workload-token>"
```

Reference the OCI chart in your `Application` (omit `oci://` from `repoURL`):

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: external-secrets
  namespace: argocd
spec:
  project: platform
  source:
    repoURL: ghcr.io/external-secrets/charts
    chart: external-secrets
    targetRevision: 0.14.3
  destination:
    server: https://kubernetes.default.svc
    namespace: external-secrets
```

> [!NOTE]
> For public OCI registries (such as `registry-1.docker.io/bitnamicharts` or `ghcr.io/prometheus-community/charts`), you still need a repository Secret with `enableOCI: "true"` if Argo CD cannot infer OCI from the URL, or you can pass `oci://` directly in `repoURL` on Argo CD v2.12+ without pre-registering public anonymous registries.

## Testing Chart Discovery Locally

Verify that Argo CD can reach and render a registered repository before creating an `Application`:

```bash
argocd repo list
argocd repo add https://charts.internal.example.com --type helm --name internal-charts
```

## Failure Modes

- **`chart` and `path` both set:** `Application` validation rejects a single `source` that specifies both `chart` (for Helm/OCI repos) and `path` (for Git repos). Use `sources:` (multi-source) to combine an external Helm chart with values files from a Git repository.
- **`oci://` prefix mismatch:** If your repository Secret sets `url: ghcr.io/acme/charts` without `oci://`, your `Application` `repoURL` must match `ghcr.io/acme/charts` identically. A mismatch causes Argo CD to skip the credentials and fail with `401 Unauthorized`.
- **Mutable `targetRevision` ranges:** Setting `targetRevision: 4.11.*` or `HEAD` breaks GitOps auditability because `repo-server` cache TTLs determine when a new chart version is picked up. Always pin exact chart versions (`4.11.3`) and automate bumps with Renovate or Dependabot.
