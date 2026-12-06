---
title: Kubernetes Manifests as Nix Modules
---

# Kubernetes Manifests as Nix Modules

## Keep a small vanilla cluster declarative

An experimental Kubernetes cluster on NixOS can keep node configuration and host services in Nix while leaving Kubernetes objects in their own declarative layer. Start with a minimal control plane, a supported CNI, and a reproducible worker configuration; record how certificates, node addresses, and upgrades are managed. This is a useful learning setup, but it still needs datastore backup and recovery testing before it can host important workloads.

The [small vanilla Kubernetes-on-NixOS example](https://stephank.nl/p/2025-11-17-a-small-vanilla-kubernetes-install-on-nixos.html) is a starting point for comparing host-level and cluster-level configuration.

YAML templating engines such as Helm and Kustomize treat Kubernetes manifests as untyped text or loosely patched trees. Whitespace errors, mismatched `matchLabels` selectors between a `Deployment` and its `Service`, and stale `containerPort` numbers frequently surface only after `kubectl apply` rejects the payload—or worse, silently route traffic to zero pods. Evaluating Kubernetes manifests through the NixOS module system (`lib.evalModules`) replaces string interpolation with typed options, static cross-resource references, and compile-time schema validation.

## Modeling Resources with `lib.evalModules`

The NixOS module system (`pkgs.lib.evalModules`) is not tied to operating system configuration; it is a general-purpose, typed configuration merger. Defining a Kubernetes workload as a Nix module gives you:

- **Typed options**: `lib.types.port`, `lib.types.str`, `lib.types.attrsOf`, and `lib.types.submodule` catch type mismatches during `nix eval`.
- **Single source of truth**: A `Service` reads `config.app.port` and `config.app.labels` directly from the evaluated module `config`, eliminating selector drift.
- **Composable overrides**: Environment-specific overlays (`dev.nix`, `prod.nix`) use `lib.mkDefault`, `lib.mkForce`, and `lib.mkIf` without duplicating YAML files.

### Minimal Workload Module

```nix
# modules/web-service.nix
{ lib, config, ... }:
let
  cfg = config.services.web;
in
{
  options = {
    services.web = {
      name = lib.mkOption {
        type = lib.types.str;
        default = "web-api";
        description = "Kubernetes resource name prefix.";
      };

      namespace = lib.mkOption {
        type = lib.types.str;
        default = "default";
      };

      image = lib.mkOption {
        type = lib.types.str;
        description = "OCI image reference with immutable tag or digest.";
      };

      replicas = lib.mkOption {
        type = lib.types.ints.positive;
        default = 2;
      };

      port = lib.mkOption {
        type = lib.types.port;
        default = 8080;
      };
    };

    # Collect generated Kubernetes resource attrsets from all modules
    kubernetes.resources = lib.mkOption {
      type = lib.types.listOf lib.types.attrs;
      default = [ ];
    };
  };

  config.kubernetes.resources =
    let
      labels = {
        "app.kubernetes.io/name" = cfg.name;
        "app.kubernetes.io/managed-by" = "nix";
      };
    in
    [
      {
        apiVersion = "apps/v1";
        kind = "Deployment";
        metadata = {
          inherit (cfg) name namespace;
          inherit labels;
        };
        spec = {
          inherit (cfg) replicas;
          selector.matchLabels = labels;
          template = {
            metadata.inherit labels;
            spec = {
              securityContext.runAsNonRoot = true;
              containers = [
                {
                  name = cfg.name;
                  inherit (cfg) image;
                  ports = [ { containerPort = cfg.port; } ];
                  securityContext = {
                    allowPrivilegeEscalation = false;
                    readOnlyRootFilesystem = true;
                  };
                }
              ];
            };
          };
        };
      }
      {
        apiVersion = "v1";
        kind = "Service";
        metadata = {
          inherit (cfg) name namespace;
          inherit labels;
        };
        spec = {
          selector = labels;
          ports = [
            {
              port = 80;
              targetPort = cfg.port;
            }
          ];
        };
      }
    ];
}
```

## Serializing Evaluated Modules to Multi-Document YAML

Because JSON is valid YAML 1.2, Kubernetes accepts JSON directly. When human-readable multi-document YAML (`---` separated) is preferred for GitOps diffs or `kubectl apply -f`, serialize `evaluated.config.kubernetes.resources` with `pkgs.runCommand` and `remarshal` or `yj` / `yq-go`:

```nix
# flake.nix (excerpt)
{
  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
      lib = pkgs.lib;

      evaluated = lib.evalModules {
        modules = [
          ./modules/web-service.nix
          {
            services.web = {
              image = "registry.internal/platform/api-server:v1.4.0";
              replicas = 3;
              port = 9090;
            };
          }
        ];
      };

      manifestsJson = pkgs.writeText "manifests.json"
        (builtins.toJSON evaluated.config.kubernetes.resources);
    in
    {
      packages.${system}.manifests = pkgs.runCommand "k8s-manifests" {
        nativeBuildInputs = [ pkgs.yq-go ];
      } ''
        mkdir -p $out
        yq -p json -o yaml '.[] | split_doc' ${manifestsJson} > $out/all.yaml
      '';
    };
}
```

Running `nix build .#manifests` produces `./result/all.yaml` with deterministic key ordering and zero templating ambiguity.

## Schema Validation in CI with `kubeconform`

Nix type-checking verifies your custom module options, but it does not validate that `spec.template.spec` conforms to a specific Kubernetes API version (such as `1.31.0`). Integrating `kubeconform` as a flake check closes that gap offline inside the Nix sandbox:

```nix
# flake.nix (excerpt)
checks.${system}.k8s-schema = pkgs.runCommand "check-k8s-schema" {
  nativeBuildInputs = [ pkgs.kubeconform ];
} ''
  kubeconform \
    -strict \
    -summary \
    -kubernetes-version 1.31.0 \
    -skip CustomResourceDefinition \
    ${self.packages.${system}.manifests}/all.yaml
  touch $out
'';
```

> [!TIP]
> For clusters with Custom Resource Definitions (CRDs) such as Prometheus `ServiceMonitor` or Istio `VirtualService`, fetch the JSON schemas as a fixed-output derivation (`fetchFromGitHub` on `datreeio/CRDs-catalog`) and pass `-schema-location` to `kubeconform` so CRD validation also runs offline inside the Nix sandbox.

## Ecosystem Frameworks: `kubenix` and `nixidy`

While hand-rolled `lib.evalModules` works well for small teams, two mature ecosystem frameworks extend this pattern:

- **`kubenix`**: Generates full NixOS module options directly from Kubernetes OpenAPI specifications (and custom CRDs), giving you type-checked `kubernetes.resources.deployments.<name>` options out of the box alongside built-in Docker image wiring.
- **`nixidy`**: Built specifically for Argo CD and GitOps workflows, providing typed Kubernetes options, Helm chart rendering via `nixhelm`, and per-application output trees ready for Argo CD `Application` syncs.

> [!CAUTION]
> Never emit `kind: Secret` resources containing plaintext `data` or `stringData` from Nix modules. Anything evaluated into `manifests.json` or `all.yaml` is stored world-readable in `/nix/store`. Use `ExternalSecret` (External Secrets Operator) or `SealedSecret` references inside Nix-generated manifests instead.

## Failure-Mode Analysis

| Failure Mode | Symptom | Root Cause | Remediation |
| :--- | :--- | :--- | :--- |
| `infinite recursion encountered` | `nix eval` aborts with stack overflow | Module `config` reads an attribute that depends unconditionally on the same `config` path | Wrap conditional blocks with `lib.mkIf` or separate `options` from `config` cleanly |
| Kubernetes rejects `null` fields | `kubectl apply` or `kubeconform` fails on `null` value for optional string/int | Nix attrset includes `foo = null;` instead of omitting the key | Filter nulls with `lib.filterAttrs (_: v: v != null)` before serialization |
| CRD validation fails offline | `kubeconform` errors with `could not find schema` in Nix sandbox | Sandbox blocks network access to remote schema registries | Pre-fetch CRD JSON schemas via `fetchFromGitHub` and pass `-schema-location` |
| Plaintext secret in `/nix/store` | CI security scanner flags base64 credentials in `result/all.yaml` | `Secret` manifest generated with `stringData` inside Nix | Generate `ExternalSecret` or `SealedSecret` manifests referencing external secret stores |
| List merging overwrites entries | Override module replaces `containers` list instead of patching one field | Nix `listOf attrs` concatenates lists rather than merging items by name | Model named items as `lib.types.attrsOf (lib.types.submodule ...)` and convert with `lib.attrValues` at serialization |

For rendering existing upstream Helm charts through Nix, see [Helm Charts from Nix](03-helm-charts-from-nix.md), and for wiring these generated manifests into Argo CD or Flux, see [GitOps with Argo CD and Flux](04-gitops-argo-flux.md).
