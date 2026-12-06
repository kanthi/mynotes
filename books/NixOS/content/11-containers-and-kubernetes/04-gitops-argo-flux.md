---
title: GitOps with Argo CD and Flux
---

# GitOps with Argo CD and Flux

GitOps controllers such as Argo CD and Flux continuously reconcile cluster state against declarative manifests stored in Git or OCI registries. Integrating Nix into a GitOps workflow requires deciding where Nix evaluation happens: inside the CI pipeline before artifacts reach the cluster, or inside the cluster's reconciliation controller itself.

Running Nix evaluation inside a cluster control plane introduces significant operational overhead—large `nixpkgs` evaluations can exhaust `argocd-repo-server` memory, and uncached builds stall reconciliation loops. Conversely, pre-rendering manifests in CI and publishing signed OCI artifacts or rendered Git branches keeps the cluster control plane minimal, fast, and auditable while preserving full Nix reproducibility.

## Choosing the Reconciliation Boundary

| Architecture | Evaluation Location | Cluster Footprint | Typical Latency | Best For |
| :--- | :--- | :--- | :--- | :--- |
| CI Pre-Rendered Git Branch | CI Runner | Zero Nix binaries in cluster | Seconds (plain YAML sync) | Most production clusters with Argo CD or Flux |
| CI Signed OCI Artifacts | CI Runner | Zero Nix binaries; Cosign verify in Flux | Seconds (OCI pull) | Air-gapped or supply-chain-hardened Flux clusters |
| Argo CD CMP v2 Sidecar | `argocd-repo-server` pod | Nix + remote store cache in cluster | 10–90s per eval (cached) | Self-service monorepos requiring live PR previews without CI pushback |

> [!IMPORTANT]
> Never embed plaintext secrets into Nix derivations that generate GitOps manifests. Everything evaluated by Nix is written to `/nix/store`, which is world-readable on build hosts and caches. Reference `ExternalSecret`, `SealedSecret`, or SOPS-encrypted resources instead.

## Architecture 1: CI Pre-Rendering for Argo CD and Flux

In the pre-rendered pattern, your source repository holds `flake.nix` and typed Nix modules, while CI builds each environment's manifest tree (`nix build .#manifests-prod`), validates schemas and policies (`kubeconform`, `kyverno`), and publishes the resulting YAML.

### Flake Outputs for Multi-Environment Manifests

A clean flake exposes one output package per cluster environment and a matching `checks` target so `nix flake check` catches invalid Kubernetes resources before any manifest is published:

```nix
{
  description = "GitOps manifest generator with policy validation";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = nixpkgs.legacyPackages.${system};
        yamlFormat = pkgs.formats.yaml { };

        mkEnvironment = { name, namespace, replicas, imageTag }:
          let
            deployment = yamlFormat.generate "deployment.yaml" {
              apiVersion = "apps/v1";
              kind = "Deployment";
              metadata = {
                name = "payments-api";
                inherit namespace;
                labels."app.kubernetes.io/name" = "payments-api";
              };
              spec = {
                inherit replicas;
                selector.matchLabels."app.kubernetes.io/name" = "payments-api";
                template = {
                  metadata.labels."app.kubernetes.io/name" = "payments-api";
                  spec.containers = [{
                    name = "payments-api";
                    image = "ghcr.io/example/payments-api:${imageTag}";
                    securityContext = {
                      allowPrivilegeEscalation = false;
                      readOnlyRootFilesystem = true;
                      runAsNonRoot = true;
                    };
                  }];
                };
              };
            };
          in
          pkgs.runCommand "manifests-${name}" { } ''
            mkdir -p "$out"
            cp ${deployment} "$out/deployment.yaml"
          '';

        prodManifests = mkEnvironment {
          name = "prod";
          namespace = "payments-prod";
          replicas = 4;
          imageTag = "sha256-9f86d081884c7d659a2feaa0c55ad015";
        };
      in {
        packages.manifests-prod = prodManifests;

        checks.kubeconform-prod = pkgs.runCommand "kubeconform-prod" {
          nativeBuildInputs = [ pkgs.kubeconform ];
        } ''
          kubeconform -strict -kubernetes-version 1.32.0 ${prodManifests}/*.yaml
          touch "$out"
        '';
      });
}
```

### Delivering Signed OCI Artifacts to Flux

Flux v2 natively reconciles `OCIRepository` resources and verifies Cosign signatures before applying manifests. In CI, build the Nix output, push it as an OCI artifact with `flux push artifact`, and sign it:

```bash
nix flake check
nix build .#manifests-prod -o result-prod

flux push artifact oci://ghcr.io/example/cluster-manifests:prod-"${GITHUB_SHA}" \
  --path=./result-prod \
  --source="$(git config --get remote.origin.url)" \
  --revision="$(git branch --show-current)@sha1:${GITHUB_SHA}"

cosign sign --yes "ghcr.io/example/cluster-manifests:prod-${GITHUB_SHA}"
```

On the cluster, configure Flux to verify the keyless OIDC signature from your CI identity before reconciling the `Kustomization`:

```yaml
apiVersion: source.toolkit.fluxcd.io/v1beta2
kind: OCIRepository
metadata:
  name: prod-manifests
  namespace: flux-system
spec:
  interval: 1m
  url: oci://ghcr.io/example/cluster-manifests
  ref:
    semver: "*"
  verify:
    provider: cosign
    matchOIDCIdentity:
      - issuer: "^https://token.actions.githubusercontent.com$"
        subject: "^https://github.com/example/infra/\\.github/workflows/release\\.yml@refs/heads/main$"
---
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: prod-workloads
  namespace: flux-system
spec:
  interval: 5m
  path: ./
  prune: true
  sourceRef:
    kind: OCIRepository
    name: prod-manifests
```

> [!TIP]
> Because Flux pulls the OCI artifact directly, you do not need to commit generated YAML back into Git, eliminating merge conflicts on automated PRs and keeping Git history focused on Nix source changes.

## Architecture 2: Argo CD Config Management Plugin (CMP v2)

When teams want Argo CD to evaluate `flake.nix` directly on repository changes, Argo CD requires a **CMP v2 sidecar container** attached to `argocd-repo-server` (legacy `configManagementPlugins` entries in `argocd-cm` were removed in Argo CD v2.x/v3.x).

### Building the Nix CMP Sidecar Image

Build a minimal container image containing `nix`, `git`, `cacert`, and the CMP entrypoint using `pkgs.dockerTools.buildLayeredImage`:

```nix
{ pkgs, argocdCmpBinary }:

pkgs.dockerTools.buildLayeredImage {
  name = "ghcr.io/example/argocd-nix-cmp";
  tag = "latest";
  contents = [
    pkgs.nix
    pkgs.git
    pkgs.cacert
    pkgs.coreutils
    pkgs.bash
    argocdCmpBinary
  ];
  config = {
    Entrypoint = [ "/bin/argocd-cmp-server" ];
    Env = [
      "NIX_CONFIG=experimental-features = nix-command flakes\nsandbox = false\nsubstituters = https://cache.nixos.org https://cache.internal.example\ntrusted-public-keys = cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY= cache.internal.example:AAAA..."
      "SSL_CERT_FILE=/etc/ssl/certs/ca-bundle.crt"
    ];
  };
}
```

### Plugin Definition and Sidecar Patch

Mount the `plugin.yaml` ConfigMap into the sidecar at `/home/argocd/cmp-server/config/plugin.yaml` and share `/var/run/argocd` and `/home/argocd/cmp-server/plugins` with `argocd-repo-server`:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: nix-cmp-plugin
  namespace: argocd
data:
  plugin.yaml: |
    apiVersion: argoproj.io/v1alpha1
    kind: ConfigManagementPlugin
    metadata:
      name: nix-flake
    spec:
      version: v1.0
      discover:
        fileName: "flake.nix"
      generate:
        command: ["bash", "-c"]
        args:
          - |
            set -euo pipefail
            out=$(nix build --no-link --print-out-paths ".#${ARGOCD_ENV_NIX_ATTR:-manifests}")
            find "$out" -type f \( -name '*.yaml' -o -name '*.yml' -o -name '*.json' \) -exec cat {} + -exec printf '\n---\n' \;
```

In the `Application` manifest, pass `NIX_ATTR` via `spec.source.plugin.env`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: payments-prod
  namespace: argocd
spec:
  project: default
  source:
    repoURL: https://github.com/example/infra.git
    targetRevision: main
    path: clusters/prod
    plugin:
      name: nix-flake
      env:
        - name: NIX_ATTR
          value: manifests-prod
  destination:
    server: https://kubernetes.default.svc
    namespace: payments-prod
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
```

## Synchronizing Container Digests with `flake.lock`

A common GitOps gap occurs when container images are built in one pipeline and Kubernetes manifests are updated in another, leaving a window where manifests reference tags that do not yet exist in the registry. When both the container image derivation ([Container Images Built with Nix](01-container-images-with-nix.md)) and the manifest generator live in the same flake or are linked as flake inputs, the manifest references `${image.imageName}:${image.imageTag}` directly from the Nix evaluation. Updating `flake.lock` atomically updates both the binary inside the container and the tag inside the Kubernetes `Deployment`.

## Failure Modes and Mitigations

### `argocd-repo-server` OOMKills During `nix eval`

Evaluating `nixpkgs` inside a sidecar container with a 512Mi memory limit routinely triggers Linux OOMKills, especially when multiple `Application` resources reconcile concurrently.

- **Fix**: Prefer Architecture 1 (CI pre-rendering) for production clusters. If you must use a CMP v2 sidecar, allocate at least 4Gi memory to the sidecar, configure a dedicated Harmonia or Attic binary cache on the cluster network, and set `ARGOCD_EXEC_TIMEOUT` to `180s`.

### Infinite `OutOfSync` Flapping from Impure Evaluation

If a Nix expression uses `builtins.currentTime`, `builtins.getEnv`, or an unpinned flake input, every CMP `generate` run produces different annotations or timestamps, causing Argo CD to report `OutOfSync` continuously.

- **Fix**: Never pass `--impure` in `plugin.yaml`. Run `nix flake check` in CI to verify pure evaluation, and strip dynamic timestamps from any wrapped Helm charts.

### Sandbox Failures Inside Unprivileged Pods

Inside Kubernetes pods without `SYS_ADMIN` capabilities or user namespaces, Nix's Linux build sandbox (`sandbox = true`) fails with `clone: Operation not permitted`.

- **Fix**: Set `sandbox = false` in the sidecar's `NIX_CONFIG` only when the sidecar exclusively evaluates pure manifest derivations from trusted internal repositories, or delegate actual builds to an external remote Nix builder over SSH and fetch only pre-built paths from an internal binary cache.

### Unpruned `/nix/store` Exhausting Ephemeral Storage

Repeated `nix build` invocations inside an `emptyDir` or PVC mounted at `/nix/store` fill node ephemeral storage and evict the `argocd-repo-server` pod.

- **Fix**: Mount `/nix/store` on a dedicated PVC with a periodic `nix-collect-garbage --delete-older-than 3d` CronJob or sidecar loop, and set `max-free` / `min-free` thresholds in `NIX_CONFIG`.

## Related Topics

- [Container Images Built with Nix](01-container-images-with-nix.md) for deterministic image tags consumed by GitOps manifests.
- [Helm Charts Generated from Nix](03-helm-charts-from-nix.md) for rendering upstream Helm charts inside GitOps pipelines.
- [Service Mesh and Observability](05-service-mesh-observability.md) for validating Gateway API, Cilium, and telemetry manifests before GitOps sync.

### Bootstrapping a single-node K3s host with GitOps

A compact self-hosted cluster can combine a NixOS host flake with K3s and Flux: NixOS establishes the machine, networking, storage, and K3s service, while Flux reconciles Kubernetes manifests from Git. Keep the host modules and Kubernetes configuration as separate concerns so host upgrades and application changes have clear ownership. A separate shared module repository can help when systems have different release schedules.

If the Git server itself runs inside the cluster, plan for the bootstrap loop: after a host failure, the cluster cannot fetch the repository it needs to restore itself. Keep a recoverable copy of the infrastructure repository outside the cluster or provide a host-level Git service until the in-cluster service is healthy. Protect the recovery branch against force-pushes and document the order for restoring the host, Git service, and Flux state.

Treat the first deployment command as destructive when it runs Disko against the system disk. Identify system and data disks explicitly, preserve data disks in the layout, and rehearse recovery before automating a wipe-and-reinstall path.

Source note: [a declarative single-node NixOS and K3s cluster](https://github.com/niki-on-github/nixos-k3s).

