---
title: Managing Terraform Providers with Nix
---

# Managing Terraform Providers with Nix

Terraform separates its CLI binary from cloud provider plugins, downloading providers on demand during `terraform init` and recording cryptographic hashes in `.terraform.lock.hcl`. In multi-developer teams and CI pipelines, this model breaks down in three ways: upstream registry rate limits or outages halt builds, `.terraform.lock.hcl` generated on an `aarch64-darwin` laptop lacks `linux_amd64` checksums required by CI runners, and `terraform` CLI versions drift across workstations.

Nix resolves all three problems by packaging both the Terraform binary and its provider plugins inside `/nix/store`. Using `pkgs.terraform.withPlugins`, `terraform init` resolves providers from an immutable local filesystem mirror without network access, while `terranix` optionally replaces repetitive HCL blocks with typed NixOS-style modules.

## Packaging Providers with `terraform.withPlugins`

In `nixpkgs`, `pkgs.terraform.withPlugins` wraps the `terraform` binary with a generated plugin directory and `TF_CLI_CONFIG_FILE` pointing to `/nix/store`. Every developer and CI job running inside the flake `devShell` receives the exact same CLI and provider versions.

```nix
{
  description = "Reproducible Terraform environment with pinned providers";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = import nixpkgs {
          inherit system;
          # Required if using BSL-licensed Terraform >= 1.6
          config.allowUnfree = true;
        };

        tf = pkgs.terraform.withPlugins (p: [
          p.aws
          p.cloudflare
          p.hcloud
          p.null
        ]);
      in {
        devShells.default = pkgs.mkShell {
          packages = [
            tf
            pkgs.tflint
            pkgs.trivy
          ];
        };

        checks.terraform-validate = pkgs.runCommand "terraform-validate" {
          nativeBuildInputs = [ tf ];
          src = ./infra;
        } ''
          cp -r "$src" work
          chmod -R +w work
          cd work
          terraform init -backend=false -input=false
          terraform validate
          touch "$out"
        '';
      });
}
```

> [!NOTE]
> Starting with Terraform 1.6, HashiCorp switched Terraform from MPL-2.0 to the Business Source License (BSL), so `nixpkgs` marks `pkgs.terraform` as unfree (`config.allowUnfree = true`). For an MPL-2.0 open-source binary without unfree configuration, see [OpenTofu Integration](02-opentofu-integration.md).

## Pinning Custom or Unlisted Providers with `mkProvider`

When you need a newer provider release than the one in your `nixpkgs` revision, or a third-party provider not yet packaged in `nixpkgs`, build it from source or wrap its official release binary using `pkgs.terraform-providers.mkProvider`:

```nix
{ pkgs }:

let
  customProvider = pkgs.terraform-providers.mkProvider {
    owner = "hetznercloud";
    repo = "terraform-provider-hcloud";
    rev = "v1.50.0";
    hash = "sha256-0000000000000000000000000000000000000000000000000000000000000000";
    vendorHash = "sha256-0000000000000000000000000000000000000000000000000000000000000000";
    homepage = "https://registry.terraform.io/providers/hetznercloud/hcloud/latest";
    spdx = "MIT";
    provider-source-address = "registry.terraform.io/hetznercloud/hcloud";
  };

  tf = pkgs.terraform.withPlugins (p: [
    p.aws
    customProvider
  ]);
in
tf
```

Setting `provider-source-address` to match the `source` attribute in your `required_providers` block ensures `terraform init` maps `hetznercloud/hcloud` directly to your custom derivation inside `/nix/store`.

## Generating `config.tf.json` with Terranix

HCL lacks first-class module options, conditional composition (`mkIf`), and cross-environment assertions. **Terranix** compiles NixOS-style modules directly into `config.tf.json`, which Terraform consumes natively alongside or instead of `.tf` files.

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
    terranix.url = "github:terranix/terranix";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, terranix, flake-utils }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = import nixpkgs {
          inherit system;
          config.allowUnfree = true;
        };

        tf = pkgs.terraform.withPlugins (p: [ p.hcloud ]);

        tfConfig = terranix.lib.terranixConfiguration {
          inherit system;
          modules = [{
            terraform.required_providers.hcloud.source = "hetznercloud/hcloud";

            provider.hcloud = {
              # Read from HCLOUD_TOKEN environment variable at apply time, never Nix store
            };

            resource.hcloud_network.core = {
              name = "prod-core";
              ip_range = "10.40.0.0/16";
            };

            resource.hcloud_network_subnet.nodes = {
              network_id = "\${hcloud_network.core.id}";
              type = "cloud";
              network_zone = "eu-central";
              ip_range = "10.40.1.0/24";
            };
          }];
        };
      in {
        packages.tf-json = tfConfig;

        apps.plan = {
          type = "app";
          program = toString (pkgs.writeShellScript "tf-plan" ''
            set -euo pipefail
            workdir=$(mktemp -d)
            trap 'rm -rf "$workdir"' EXIT
            cp ${tfConfig} "$workdir/config.tf.json"
            cd "$workdir"
            ${tf}/bin/terraform init -input=false
            ${tf}/bin/terraform plan
          '');
        };
      });
}
```

> [!CAUTION]
> Never interpolate API tokens, private keys, or database passwords into `terranix` modules. Any string evaluated by Nix is written into `config.tf.json` inside `/nix/store`. Pass credentials through `TF_VAR_*` environment variables, OIDC workload identity, or Terraform `data` sources evaluated at runtime.

## Failure Modes and Mitigations

### `.terraform.lock.hcl` Hash Mismatches Across Platforms

If `.terraform.lock.hcl` is committed to Git after running `terraform init` on macOS without `-platform=linux_amd64`, CI runners on NixOS Linux fail with `provider does not match any of the checksums recorded in the dependency lock file`.

- **Fix**: Either exclude `.terraform.lock.hcl` when providers are exclusively managed via `terraform.withPlugins` in a Nix flake (since `flake.lock` already pins the exact provider derivation hashes), or generate lockfiles with `terraform providers lock -platform=linux_amd64 -platform=darwin_arm64` if non-Nix tooling also runs against the repo.

### `terraform init` Attempting Network Access in Nix Checks

Running `terraform init` inside `nix flake check` fails in the Nix build sandbox if a module references an external Git/registry module source or a provider missing from `withPlugins`.

- **Fix**: Vendor all Terraform modules locally in the flake source tree (or fetch them via `builtins.fetchGit` / flake inputs), include every required provider in `withPlugins`, and pass `-backend=false` during offline `checks` so state backends like S3 are not contacted.

### `terraform_data` / `local-exec` Provisioners Failing on Non-NixOS Assumptions

Scripts invoked via `local-exec` often hardcode `/bin/bash` or `curl` and fail inside minimal CI containers or Nix sandboxes.

- **Fix**: Include required CLI utilities in `pkgs.mkShell.packages` and avoid `local-exec` in favor of declarative cloud-init or post-provisioning tools such as `nixos-anywhere`.

## Related Topics

- [OpenTofu Integration](02-opentofu-integration.md) for MPL-2.0 licensing, client-side state encryption, and `tofu test` workflows.
- [Cloud Provider Configuration](04-cloud-provider-config.md) for provisioning NixOS images across AWS, GCP, and Hetzner.
- [Single-File Multi-Tenant NixOS with Terranix and OpenTofu](08-multi-tenant-terranix-opentofu-deployer.md) for driving per-site GCP VMs, WireGuard meshes, BIND DNSSEC, and VictoriaMetrics/VictoriaLogs/Grafana from one Nix file per tenant.

## Keep infrastructure provisioning and machine configuration separate

Terraform can create provider resources while Nix builds the operating-system image or configuration; a deployment tool then activates that configuration. Make the boundary explicit: Terraform owns cloud resources and their state, while the Nix flake owns the packages, services, and host settings. Pass only the minimum machine identity and bootstrap data across the boundary. Avoid having Terraform and a Nix deployment tool both mutate the same resource, and ensure sensitive outputs are not written into ordinary plan artifacts. This end-to-end split is illustrated by [Terraform with Nix](https://jonascarpay.com/posts/2022-09-19-declarative-deployment.html) and [Terraform, NixOS, and Colmena](https://guillaumebogard.dev/posts/declarative-server-management-with-nix/).
