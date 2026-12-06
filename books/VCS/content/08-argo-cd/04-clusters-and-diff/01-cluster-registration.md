---
title: Cluster Registration
---

# Cluster Registration

A single Argo CD control plane can manage workloads across dozens of remote Kubernetes clusters. To target an external cluster, Argo CD stores its API endpoint, TLS trust bundle, and authentication credentials as a labeled Kubernetes `Secret` in the `argocd` namespace.

## How Cluster Secrets Work

Every registered cluster corresponds to a `Secret` carrying the label `argocd.argoproj.io/secret-type: cluster`. The `argocd-application-controller` watches these secrets and opens informer connections to each target API server.

An imperative registration via the CLI creates this secret automatically:

```bash
argocd cluster add prod-eu-west-1 --name prod-eu
```

Under the hood, `argocd cluster add` creates a `ServiceAccount` (`argocd-manager`), binds it to a `ClusterRole` (`argocd-manager-role`) in the target cluster, extracts its token and CA certificate, and writes the cluster `Secret` back to the `argocd` namespace.

## Declarative GitOps Cluster Registration

In production, register clusters declaratively using a `Secret` manifest (encrypted with SOPS, SealedSecrets, or ExternalSecrets) rather than running `argocd cluster add` from a laptop:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: cluster-prod-eu
  namespace: argocd
  labels:
    argocd.argoproj.io/secret-type: cluster
    env: prod
    region: eu-west-1
type: Opaque
stringData:
  name: prod-eu
  server: https://k8s-api.prod-eu.example.com:6443
  config: |
    {
      "bearerToken": "<service-account-token>",
      "tlsClientConfig": {
        "insecure": false,
        "caData": "<base64-encoded-ca-pem>"
      }
    }
```

### Cloud IAM Authentication (EKS, GKE, AKS)

Long-lived static bearer tokens are a security liability. On managed Kubernetes, configure `execProviderConfig` inside `config` so Argo CD exchanges short-lived cloud IAM credentials instead of storing static tokens:

```json
{
  "awsAuthConfig": {
    "clusterName": "prod-eu-eks",
    "roleARN": "arn:aws:iam::123456789012:role/argocd-deployer"
  },
  "tlsClientConfig": {
    "insecure": false,
    "caData": "<base64-encoded-ca-pem>"
  }
}
```

For GKE or AKS, use `execProviderConfig` with `gke-gcloud-auth-plugin` or `kubelogin` respectively, ensuring the binary is present in the `argocd-application-controller` and `argocd-server` container images.

## Scoping Permissions: `namespaces` and `clusterResources`

By default, Argo CD assumes cluster-wide read/write access on registered clusters (`argocd-manager` bound to `ClusterRole`). For least-privilege multi-tenant setups where Argo CD should only manage specific namespaces:

1. Bind `argocd-manager` only to `Role`s in the permitted namespaces on the target cluster.
2. Set `namespaces` in the cluster `Secret` so Argo CD does not attempt cluster-wide `list`/`watch` calls that would fail with `403 Forbidden`:

```yaml
stringData:
  name: tenant-a-cluster
  server: https://k8s-api.tenant.example.com:6443
  namespaces: "team-a-dev,team-a-staging"
  clusterResources: "false"
  config: |
    {
      "bearerToken": "<namespaced-sa-token>",
      "tlsClientConfig": {
        "insecure": false,
        "caData": "<base64-encoded-ca-pem>"
      }
    }
```

> [!CAUTION]
> Never set `"insecure": true` in `tlsClientConfig` for production clusters. Skipping TLS verification exposes cluster credentials to man-in-the-middle interception on every API call.

## Scaling Across Many Clusters: Controller Sharding

A single `argocd-application-controller` pod holds an in-memory informer cache for every resource in every registered cluster. Once you exceed roughly 15–20 clusters or thousands of applications, shard the controller across multiple replicas in `argocd-cmd-params-cm`:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: argocd-cmd-params-cm
  namespace: argocd
data:
  controller.sharding.algorithm: consistent-hashing
```

Scale the `argocd-application-controller` StatefulSet replicas to match your cluster count, and verify cluster assignment:

```bash
argocd cluster list
```

`consistent-hashing` distributes clusters evenly across controller shards without reshuffling every cluster when a single replica restarts.

## Common Failure Modes

- **`server` URL mismatch in `Application` specs:** `spec.destination.server` must match the exact `server` string in the cluster `Secret` (including scheme and port, or `name` if using `spec.destination.name`). Trailing slashes cause `cluster not found` errors.
- **Expired Kubernetes 1.24+ ServiceAccount tokens:** Manually generated `kubectl create token` tokens expire after 1 hour by default. Use `execProviderConfig` / IAM roles or a non-expiring token secret only where strictly necessary and rotated.
- **Controller OOMKill on unsharded multi-cluster setups:** Watching all CRDs and Secrets across 30+ clusters in a single controller pod exhausts memory; enable `consistent-hashing` sharding and exclude noisy unused resources via `resource.exclusions` in `argocd-cm`.
