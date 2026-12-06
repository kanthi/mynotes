---
title: Install Methods
---
# Install Methods

Argo CD ships three first-class installation mechanisms: upstream raw manifests, a Kustomize overlay referencing those manifests, and the community-maintained Helm chart (`argo-helm`). Selecting the right method depends on whether you want a fast lab setup, GitOps self-management without templating, or Helm-driven multi-environment parameterization.

## Comparing Installation Approaches

| Method | Best For | Upgrade Mechanism | Customization Style |
| --- | --- | --- | --- |
| **Upstream `install.yaml`** | Fast lab bootstrap, minimal tooling | `kubectl apply --server-side` | Edit ConfigMaps post-install |
| **Kustomize overlay** | Production GitOps & self-management | Bump remote tag in `kustomization.yaml` | Strategic merge / JSON patches |
| **Helm chart (`argo-cd`)** | Teams standardized on Helm/OCI | `helm upgrade` or Argo CD Helm `Application` | `values.yaml` overrides |

Upstream also provides three manifest variants:
- `manifests/install.yaml`: Full cluster-scoped installation with UI, API server, Dex SSO, Notifications, and ApplicationSet controllers.
- `manifests/core-install.yaml`: Headless installation omitting `argocd-server` and `argocd-dex-server` (managed purely via CRDs or `argocd` CLI `--core`).
- `manifests/ha/install.yaml`: High-availability topology with Redis HA (`redis-ha` Sentinel), multi-replica `repo-server`, and multi-replica `server`.

## Method 1: Upstream Manifests (Lab Bootstrap)

Pin a specific release tag (avoid `stable` in production so a minor/major bump never surprises you) and apply with Server-Side Apply:

```bash
kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -

ARGOCD_VERSION="v2.14.11"
kubectl apply --server-side --force-conflicts -n argocd \
  -f "https://raw.githubusercontent.com/argoproj/argo-cd/${ARGOCD_VERSION}/manifests/install.yaml"
```

> [!IMPORTANT]
> Always pass `--server-side` when applying Argo CD manifests. The `applicationsets.argoproj.io` and `applications.argoproj.io` CRDs exceed Kubernetes's 262,144-byte `kubectl.kubernetes.io/last-applied-configuration` client-side annotation limit, causing plain `kubectl apply` to fail with `metadata.annotations: Too long: must have at most 262144 bytes`.

## Method 2: Kustomize Overlay (Production GitOps)

A Kustomize overlay lets you pin the upstream release while declaratively patching `argocd-cm`, `argocd-cmd-params-cm`, and resource limits in your own Git repository without copying thousands of lines of YAML:

```yaml
# argocd-install/kustomization.yaml
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
namespace: argocd

resources:
  - https://raw.githubusercontent.com/argoproj/argo-cd/v2.14.11/manifests/install.yaml?timeout=90s

patches:
  - target:
      kind: ConfigMap
      name: argocd-cmd-params-cm
    patch: |-
      apiVersion: v1
      kind: ConfigMap
      metadata:
        name: argocd-cmd-params-cm
      data:
        server.insecure: "true"
        controller.diff.server.side: "true"
```

Preview and apply the overlay:

```bash
kubectl kustomize ./argocd-install | kubectl apply --server-side --force-conflicts -n argocd -f -
```

## Method 3: Helm Chart (OCI Registry)

The `argo-cd` Helm chart is published both as a traditional Helm repo (`https://argoproj.github.io/argo-helm`) and as an OCI artifact (`oci://ghcr.io/argoproj/argo-helm/argo-cd`):

```bash
helm upgrade --install argocd oci://ghcr.io/argoproj/argo-helm/argo-cd \
  --namespace argocd \
  --create-namespace \
  --version 7.8.23 \
  --set server.extraArgs="{--insecure}" \
  --wait
```

> [!NOTE]
> Helm v3 does not upgrade CRDs on `helm upgrade` by default. When upgrading Argo CD via Helm across minor versions, apply updated CRDs explicitly from the chart's `crds/` directory with `kubectl apply --server-side` before running `helm upgrade`.

## Verifying the Control Plane Rollout

Wait for all deployments and the controller `StatefulSet` to become ready:

```bash
kubectl rollout status deployment/argocd-server -n argocd --timeout=180s
kubectl rollout status deployment/argocd-repo-server -n argocd --timeout=180s
kubectl rollout status statefulset/argocd-application-controller -n argocd --timeout=180s
kubectl get pods -n argocd
```

Expected healthy pods:

```text
NAME                                                READY   STATUS    RESTARTS   AGE
argocd-application-controller-0                     1/1     Running   0          90s
argocd-applicationset-controller-6d8f7b9c4-x2k9p    1/1     Running   0          90s
argocd-dex-server-5f9c8d7b6-m4n2q                   1/1     Running   0          90s
argocd-notifications-controller-7c6b5a4d9-p8r3w     1/1     Running   0          90s
argocd-redis-5b4c3d2e1-t7v6y                        1/1     Running   0          90s
argocd-repo-server-8a9b7c6d5-q2w4e                  1/1     Running   0          90s
argocd-server-6e5d4c3b2-k9j8h                       1/1     Running   0          90s
```

## Failure Modes

- **CRD annotation size error**: Applying `install.yaml` without `--server-side` fails on CRDs. Re-run with `kubectl apply --server-side --force-conflicts`.
- **Redis authentication or startup failure**: If `argocd-redis` fails to start, `argocd-repo-server` and `argocd-server` enter `CrashLoopBackOff` or log `NOAUTH` / `connection refused`. Check `kubectl logs deploy/argocd-redis -n argocd` first.
- **Namespace mismatch in Kustomize**: Applying `install.yaml` into a non-`argocd` namespace without rewriting `ClusterRoleBinding` subjects leaves controllers unable to authenticate to the API server. Always set `namespace: argocd` unless using `namespace-install.yaml`.
