---
title: Helm Charts Generated from Nix
---

# Helm Charts Generated from Nix

Helm solves distribution and parameterized installation for Kubernetes applications, yet its Go-template engine introduces structural failure modes at scale. Templates manipulate YAML as raw text rather than structured data, so a misplaced `nindent` call corrupts indentation, unquoted strings like `NO` or `0644` silently coerce into booleans or decimals under YAML 1.1 parsers, and `values.yaml` carries no compile-time type safety unless paired with a manually maintained `values.schema.json`. Dependency resolution via `Chart.lock` also relies on mutable upstream repositories unless every chart digest is pinned and mirrored.

Nix eliminates these failure modes by treating Kubernetes manifests and Helm chart artifacts as pure, content-addressed derivations. Depending on your cluster deployment pipeline, Nix can act in one of three roles: rendering upstream Helm charts offline into static manifests, generating validated `.tgz` Helm chart packages with strict JSON schemas for downstream consumers, or replacing Go templates with typed NixOS-style modules.

## Architectural Patterns for Nix and Helm

Choosing the right integration boundary depends on who consumes the output and whether Helm's release lifecycle (`helm upgrade`, hooks, rollback history) is required in the cluster.

| Pattern | Nix Input | Build Output | Best Used When |
| :--- | :--- | :--- | :--- |
| Offline Chart Rendering | Upstream `.tgz` + Nix `values` | Plain YAML/JSON manifests | Argo CD, Flux, or `kubectl apply` owns rollout; zero in-cluster Helm Tiller/secret state desired |
| Chart Package Generation | Nix modules + templates | `.tgz` chart + `values.schema.json` | Platform teams distribute reusable charts to external teams or OCI registries |
| Nix-Native Module Overrides | Upstream chart + NixOS module system | Typed manifests with post-render patches | Teams want Nix `lib.mkIf`/`lib.mkOption` ergonomics while reusing upstream charts |

> [!NOTE]
> Rendering Helm charts inside a Nix derivation requires `--kube-version` and `--api-versions` flags to be passed explicitly to `helm template`, because no live Kubernetes API server is reachable inside the Nix build sandbox.

## Pattern 1: Deterministic Offline Chart Rendering

When an upstream project only ships a Helm chart, you can fetch the chart tarball as a fixed-output derivation and render it inside `pkgs.runCommand` using `pkgs.kubernetes-helm`. Because the Nix sandbox blocks network access, `helm template` cannot query a cluster or download subcharts during the build; every dependency must be present in the fetched tarball or vendored via `charts/`.

### Pinning and Rendering an Upstream Chart

The following flake defines a deterministic derivation that fetches `ingress-nginx` by exact SHA-256 hash, supplies typed values serialized from a Nix attribute set via `pkgs.formats.yaml`, and validates the rendered output with `kubeconform`.

```nix
{
  description = "Deterministic Helm chart rendering and validation";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = nixpkgs.legacyPackages.${system};
        yamlFormat = pkgs.formats.yaml { };

        ingressChart = pkgs.fetchurl {
          url = "https://github.com/kubernetes/ingress-nginx/releases/download/helm-chart-4.12.1/ingress-nginx-4.12.1.tgz";
          hash = "sha256-0000000000000000000000000000000000000000000000000000000000000000";
        };

        ingressValues = yamlFormat.generate "ingress-values.yaml" {
          controller = {
            replicaCount = 3;
            ingressClassResource = {
              name = "nginx";
              default = true;
            };
            metrics = {
              enabled = true;
              serviceMonitor.enabled = true;
            };
            resources = {
              requests = {
                cpu = "250m";
                memory = "256Mi";
              };
              limits.memory = "512Mi";
            };
          };
        };

        renderedIngress = pkgs.runCommand "ingress-nginx-manifests" {
          nativeBuildInputs = [ pkgs.kubernetes-helm ];
        } ''
          mkdir -p "$out"
          helm template ingress-nginx ${ingressChart} \
            --namespace ingress-nginx \
            --kube-version 1.32.0 \
            --api-versions monitoring.coreos.com/v1/ServiceMonitor \
            --values ${ingressValues} \
            > "$out/manifests.yaml"
        '';
      in {
        packages.ingress-manifests = renderedIngress;

        checks.validate-ingress = pkgs.runCommand "validate-ingress-manifests" {
          nativeBuildInputs = [ pkgs.kubeconform ];
        } ''
          kubeconform \
            -strict \
            -ignore-missing-schemas \
            -kubernetes-version 1.32.0 \
            ${renderedIngress}/manifests.yaml
          touch "$out"
        '';
      });
}
```

Using `pkgs.formats.yaml { }` instead of raw multi-line strings guarantees valid YAML syntax and proper JSON-compatible serialization of booleans, integers, and lists. Passing `--api-versions monitoring.coreos.com/v1/ServiceMonitor` ensures Helm conditional blocks gated on `Capabilities.APIVersions.Has` emit the `ServiceMonitor` resource even without a live cluster.

### Post-Rendering Manifest Transformations in Nix

Upstream charts frequently omit fields required by your cluster security policy, such as `automountServiceAccountToken: false` or custom pod topology spread constraints. Rather than forking the chart, you can post-render the YAML stream inside the same Nix derivation using `yq-go` or a small Python script with `ruamel.yaml`:

```nix
patchedIngress = pkgs.runCommand "ingress-nginx-patched" {
  nativeBuildInputs = [ pkgs.yq-go ];
} ''
  mkdir -p "$out"
  yq eval '
    select(.kind == "Deployment") |= (
      .spec.template.spec.automountServiceAccountToken = false
    )
  ' ${renderedIngress}/manifests.yaml > "$out/manifests.yaml"
'';
```

Every change to `ingressValues`, `ingressChart`, or the `yq` expression triggers a targeted rebuild and updates the output store path hash.

## Pattern 2: Generating Helm Chart Packages from Nix

When your platform team distributes applications to external clusters or third-party consumers that expect an OCI Helm chart (`helm install oci://...`), Nix can assemble, lint, and package the chart directory into a `.tgz` archive. Generating `Chart.yaml`, `values.yaml`, and `values.schema.json` from a single Nix source of truth prevents documentation and schema drift.

```nix
{ pkgs }:

let
  yamlFormat = pkgs.formats.yaml { };
  jsonFormat = pkgs.formats.json { };

  chartMeta = yamlFormat.generate "Chart.yaml" {
    apiVersion = "v2";
    name = "edge-api";
    description = "Stateless edge API service packaged by Nix";
    type = "application";
    version = "1.4.0";
    appVersion = "1.4.0";
  };

  defaultValues = yamlFormat.generate "values.yaml" {
    replicaCount = 2;
    image = {
      repository = "ghcr.io/example/edge-api";
      tag = "v1.4.0";
      pullPolicy = "IfNotPresent";
    };
    service = {
      type = "ClusterIP";
      port = 8080;
    };
  };

  valuesSchema = jsonFormat.generate "values.schema.json" {
    "$schema" = "https://json-schema.org/draft-07/schema#";
    type = "object";
    required = [ "replicaCount" "image" "service" ];
    additionalProperties = false;
    properties = {
      replicaCount = {
        type = "integer";
        minimum = 1;
      };
      image = {
        type = "object";
        required = [ "repository" "tag" ];
        properties = {
          repository.type = "string";
          tag.type = "string";
          pullPolicy.enum = [ "Always" "IfNotPresent" "Never" ];
        };
      };
      service = {
        type = "object";
        required = [ "type" "port" ];
        properties = {
          type.enum = [ "ClusterIP" "NodePort" "LoadBalancer" ];
          port = {
            type = "integer";
            minimum = 1;
            maximum = 65535;
          };
        };
      };
    };
  };

  deploymentTemplate = pkgs.writeText "deployment.yaml" ''
    apiVersion: apps/v1
    kind: Deployment
    metadata:
      name: {{ .Release.Name }}-edge-api
      labels:
        app.kubernetes.io/name: edge-api
        app.kubernetes.io/instance: {{ .Release.Name }}
    spec:
      replicas: {{ .Values.replicaCount }}
      selector:
        matchLabels:
          app.kubernetes.io/name: edge-api
          app.kubernetes.io/instance: {{ .Release.Name }}
      template:
        metadata:
          labels:
            app.kubernetes.io/name: edge-api
            app.kubernetes.io/instance: {{ .Release.Name }}
        spec:
          containers:
            - name: edge-api
              image: "{{ .Values.image.repository }}:{{ .Values.image.tag }}"
              imagePullPolicy: {{ .Values.image.pullPolicy }}
              ports:
                - containerPort: {{ .Values.service.port }}
                  protocol: TCP
  '';
in
pkgs.runCommand "edge-api-chart" {
  nativeBuildInputs = [ pkgs.kubernetes-helm ];
} ''
  mkdir -p work/edge-api/templates "$out"
  cp ${chartMeta} work/edge-api/Chart.yaml
  cp ${defaultValues} work/edge-api/values.yaml
  cp ${valuesSchema} work/edge-api/values.schema.json
  cp ${deploymentTemplate} work/edge-api/templates/deployment.yaml

  helm lint work/edge-api
  helm package work/edge-api --destination "$out"
''
```

Running `helm lint` inside the derivation ensures `values.schema.json` validates against `values.yaml` and all Go-template expressions parse cleanly before any artifact leaves the build step.

> [!TIP]
> Avoid writing complex Helm `_helpers.tpl` macros when generating charts from Nix. If the structure is known at Nix evaluation time, compute the resource definitions in Nix and emit minimal Go-template placeholders only for runtime values such as `.Release.Name` or environment-specific replica counts.

## Pattern 3: Typed Nix Modules and `nixidy` / `kubenix`

For internal Kubernetes platforms, maintaining both Nix modules and Go-template Helm charts duplicates work. Frameworks such as `nixidy` (built on the NixOS module system for Argo CD and raw Kubernetes manifests) and `kubenix` let you define services with `lib.mkOption`, type-check every field at Nix evaluation time, and still import upstream Helm charts as typed submodules when third-party software (such as `cert-manager` or `kube-prometheus-stack`) is only packaged as a Helm chart.

Instead of editing YAML files across staging and production directories, you compose environment modules:

```nix
{ lib, config, ... }:
{
  options.platform.ingress = {
    enable = lib.mkEnableOption "cluster ingress controller";
    replicas = lib.mkOption {
      type = lib.types.ints.positive;
      default = 2;
      description = "Number of ingress controller replicas.";
    };
  };

  config = lib.mkIf config.platform.ingress.enable {
    applications.ingress-nginx.helm.releases.ingress-nginx = {
      chart = config.charts.ingress-nginx;
      values.controller.replicaCount = config.platform.ingress.replicas;
    };
  };
}
```

This model gives you the same module override semantics (`lib.mkDefault`, `lib.mkForce`, `assertions`) used in [Kubernetes Manifests as Nix Modules](02-kubernetes-manifests-as-modules.md) while keeping third-party charts pinned in `flake.lock`.

## Failure Modes and Mitigations

### Non-Deterministic Helm Template Functions

Upstream charts occasionally call `randAlphaNum`, `genSignedCert`, or `now` inside templates. Because `helm template` executes inside a fresh Nix build each time inputs change, those functions produce different output hashes on every evaluation and trigger unnecessary Kubernetes rollouts or Argo CD sync diffs.

- **Fix**: Override certificate generation with `cert-manager` resources, replace generated passwords with references to External Secrets Operator or `sops` secrets, and set `commonAnnotations` or chart flags that disable random secret synthesis.

### Missing `lookup` Results in Offline Rendering

Helm's `lookup` function queries the live Kubernetes API server and returns an empty dictionary during `helm template`. Charts that rely on `lookup` to preserve existing TLS keys or ServiceAccount tokens across upgrades will regenerate or omit resources when rendered offline.

- **Fix**: Inspect upstream chart templates for `lookup` calls (`rg 'lookup ' templates/`) before adopting offline rendering. Supply explicit values for any resource that `lookup` would otherwise inspect, or delegate secret lifecycle to a dedicated operator.

### YAML 1.1 Type Coercion Bugs

Older Helm versions and Go YAML v2 libraries interpret unquoted `yes`, `no`, `on`, `off`, and leading-zero integers (`0644`) under YAML 1.1 rules.

- **Fix**: Generate `values.yaml` with `pkgs.formats.yaml { }` (which quotes ambiguous strings and emits explicit JSON-compatible scalars) or serialize values as JSON (`pkgs.formats.json { }`), since every valid JSON document is valid YAML 1.2 and Helm accepts JSON files via `--values`.

### Unverified OCI Chart Digests in CI

Pushing a Nix-built `.tgz` chart with `helm push` using only a mutable semantic version tag allows registry overwrites unless immutable tags or OCI digests are enforced.

- **Fix**: Capture the `Digest:` line emitted by `helm push`, sign the OCI artifact with `cosign`, and reference the chart by `@sha256:...` in downstream [GitOps with Argo CD and Flux](04-gitops-argo-flux.md) pipelines.

## Related Topics

- [Container Images Built with Nix](01-container-images-with-nix.md) for producing reproducible container images referenced inside Helm `values.yaml`.
- [Kubernetes Manifests as Nix Modules](02-kubernetes-manifests-as-modules.md) for pure Nix module definitions without Helm.
- [GitOps with Argo CD and Flux](04-gitops-argo-flux.md) for delivering Nix-rendered manifests and OCI charts to clusters.
