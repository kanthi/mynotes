---
title: 'Project: Air-Gapped BYOC Offline Installer & Multi-Environment Flux CD Monorepo'
---

# Project: Air-Gapped BYOC Offline Installer & Multi-Environment Flux CD Monorepo

Regulated enterprises and Bring-Your-Own-Cloud (BYOC) customers frequently run Kubernetes inside isolated VPCs with zero outbound internet access. Deploying a platform into an air-gapped enclave requires packaging every container image, Helm chart, Flux controller, and Cosign trust root into a verifiable offline bundle, mirroring them into an internal registry, and reconciling environments from a structured Flux CD monorepo with zero external network calls.

## Air-Gapped Packaging and Offline Verification

In an air-gapped environment, clusters cannot reach `ghcr.io`, `registry.k8s.io`, `github.com`, or `rekor.sigstore.dev`. An offline delivery pipeline solves this in three stages:

1. **Bundle Creation (Connected CI)**: Collects all workload images, sidecars, CNI/CSI images, Flux controllers, and Helm charts into a single deterministic tarball (using tools such as Zarf or `skopeo copy` to an OCI layout), along with offline Cosign verification bundles (`.sig` + `.att` + trusted root JSON).
2. **Enclave Ingestion**: Transfers the signed tarball across the air-gap boundary, verifies its SHA256 checksum and offline Cosign signature, and pushes all artifacts into the customer's internal registry (Harbor or Zot).
3. **In-Cluster Registry Rewriting**: Configures `containerd` registry mirrors or Flux `Kustomization` image/postBuild substitutions so every manifest resolves against `registry.internal.corp:5000`.

Export and verify an OCI layout bundle offline:

```bash
# Connected side: mirror image + signatures into an OCI directory
skopeo copy --all \
  docker://ghcr.io/org/platform-api@sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08 \
  oci:./offline-bundle/images/platform-api:v1.12.0

cosign save \
  --dir ./offline-bundle/signatures/platform-api \
  ghcr.io/org/platform-api@sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08

# Air-gapped side: verify offline against pinned Sigstore trusted_root.json before loading
cosign verify \
  --offline \
  --local-image ./offline-bundle/signatures/platform-api \
  --trusted-root ./offline-bundle/trusted_root.json \
  --certificate-identity-regexp "^https://github.com/org/.*" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com"
```

## Multi-Environment Flux CD Monorepo Layout

Inside the enclave, a single internal Git server (Gitea or GitLab) or internal OCI registry hosts the Flux monorepo. Separating `clusters/`, `infrastructure/`, and `apps/` prevents environment drift while keeping base definitions DRY:

```text
fleet-monorepo/
├── clusters/
│   ├── dev/
│   │   ├── flux-system/
│   │   ├── cluster-vars.yaml        # ConfigMap: ENV=dev, REGISTRY=registry.internal.corp:5000
│   │   ├── infrastructure.yaml      # Kustomization -> ../../infrastructure/overlays/dev
│   │   └── apps.yaml                # Kustomization (dependsOn: infrastructure)
│   └── prod/
│       ├── flux-system/
│       ├── cluster-vars.yaml        # ConfigMap: ENV=prod, REGISTRY=registry.internal.corp:5000
│       ├── infrastructure.yaml
│       └── apps.yaml
├── infrastructure/
│   ├── controllers/                 # Kyverno, Cert-Manager, Harbor-CSI, VictoriaMetrics
│   ├── configs/                     # ClusterIssuers, Kyverno policies, StorageClasses
│   └── overlays/{dev,prod}/
└── apps/
    ├── base/
    │   └── billing-api/
    └── overlays/{dev,prod}/
```

## Ordered Reconciliation and `postBuild` Registry Substitution

In air-gapped clusters, infrastructure controllers (CNI, internal PKI `ClusterIssuer`, and Kyverno) must be healthy before application workloads reconcile. Use `spec.dependsOn` and `postBuild.substituteFrom` on the cluster's `Kustomization` so every manifest dynamically inherits the enclave's internal registry hostname and SOPS-encrypted environment secrets:

```yaml
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: apps
  namespace: flux-system
spec:
  interval: 10m
  sourceRef:
    kind: GitRepository
    name: fleet-monorepo
  path: ./apps/overlays/prod
  prune: true
  wait: true
  timeout: 5m
  dependsOn:
    - name: infrastructure-configs
  decryption:
    provider: sops
    secretRef:
      name: sops-age-key
  postBuild:
    substituteFrom:
      - kind: ConfigMap
        name: cluster-vars
      - kind: Secret
        name: cluster-secrets
```

Inside `apps/base/billing-api/deployment.yaml`, the image reference uses `${INTERNAL_REGISTRY}` with an immutable digest:

```yaml
containers:
  - name: billing-api
    image: ${INTERNAL_REGISTRY}/org/billing-api@sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08
```

> [!IMPORTANT]
> Configure `containerd` `hosts.toml` mirrors on worker nodes in addition to `postBuild` substitution. Third-party Helm charts and operators frequently hardcode `registry.k8s.io/pause:3.10` or `docker.io/...` inside Go code for sidecars and initContainers; node-level `hosts.toml` redirection ensures those pulls still hit `registry.internal.corp:5000` without patching operator binaries.

## Offline Secrets with SOPS and Age

Because air-gapped BYOC clusters cannot call external SaaS secret managers, encrypt `Secret` manifests in the monorepo using **SOPS** with an **age** keypair provisioned during cluster bootstrap:

```bash
# Generate an offline age keypair
age-keygen -o age.agekey

# Encrypt only stringData/data fields in Git
sops --encrypt --age "$(grep 'public key:' age.agekey | awk '{print $NF}')" \
  --encrypted-regex '^(data|stringData)$' \
  --in-place clusters/prod/cluster-secrets.enc.yaml

# Load private key into flux-system for kustomize-controller decryption
kubectl -n flux-system create secret generic sops-age-key \
  --from-file=age.agekey=./age.agekey
```

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| `ImagePullBackOff` on hidden sidecars | Helm chart `initContainers` or operator-injected sidecars bypassed manifest scanning | Run a pre-export `helm template` + `kustomize build` image-extraction pass in CI and configure `containerd` `hosts.toml` mirrors |
| Offline Cosign verification fails | Fulcio/Rekor root certificates in `trusted_root.json` expired or mismatched | Bundle updated TUF `trusted_root.json` in every offline release tarball |
| Monorepo base edit breaks production | Unpinned `apps/base` change immediately reconciles into `clusters/prod` | Pin `clusters/prod` `GitRepository` to release tags (`refs/tags/prod-v*`) or separate OCI artifacts per environment |
| `apps` reconciles before `ClusterIssuer` | Missing `dependsOn` causes TLS `Certificate` resources to fail before Cert-Manager webhooks start | Chain `infrastructure-controllers` -> `infrastructure-configs` -> `apps` with `wait: true` |
