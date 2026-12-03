---
title: OpenTofu Integration
---

# OpenTofu Integration

OpenTofu is the Linux Foundation-hosted, MPL-2.0-licensed fork of Terraform. Beyond drop-in HCL and provider compatibility, OpenTofu 1.7–1.10+ introduces capabilities that pair naturally with Nix-managed infrastructure: native client-side state encryption, early variable evaluation in `backend` and `module` blocks, ephemeral/write-only secret handling, and built-in `tofu test` execution.

Because `pkgs.opentofu` in `nixpkgs` is fully open-source, you do not need `allowUnfree = true`, and `pkgs.opentofu.withPlugins` packages provider binaries in `/nix/store` using the same deterministic filesystem mirror mechanism as [Managing Terraform Providers with Nix](01-terraform-providers-with-nix.md).

## Packaging OpenTofu and Providers in a Flake

The following flake provides an offline-capable OpenTofu `devShell`, validates HCL syntax and `tofu test` suites inside `nix flake check`, and locks provider installation to `/nix/store` via a generated `tofurc` configuration.

```nix
{
  description = "OpenTofu infrastructure flake with offline checks";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = nixpkgs.legacyPackages.${system};

        tofu = pkgs.opentofu.withPlugins (p: [
          p.aws
          p.hcloud
          p.random
        ]);
      in {
        devShells.default = pkgs.mkShell {
          packages = [
            tofu
            pkgs.sops
            pkgs.nixos-anywhere
          ];
        };

        checks.tofu-validate-and-test = pkgs.runCommand "tofu-checks" {
          nativeBuildInputs = [ tofu ];
          src = ./infra;
        } ''
          cp -r "$src" work
          chmod -R +w work
          cd work
          tofu init -backend=false -input=false
          tofu validate
          tofu test
          touch "$out"
        '';
      });
}
```

### Enforcing Strict Air-Gapped Provider Resolution

By default, if a developer adds a new `required_providers` entry that is missing from `opentofu.withPlugins`, `tofu init` falls back to `registry.opentofu.org` over the network. To fail fast when an unpinned provider is introduced, generate an explicit `tofurc` file that excludes direct registry downloads:

```nix
tofuRc = pkgs.writeText "tofurc" ''
  provider_installation {
    filesystem_mirror {
      path    = "${tofu.pluginsDir or "/nonexistent"}"
      include = ["*/*"]
    }
    direct {
      exclude = ["*/*"]
    }
  }
'';
```

In `pkgs.opentofu.withPlugins`, the wrapper automatically configures `TF_CLI_CONFIG_FILE` to point at its internal plugin bundle, so `checks` running in the networkless Nix sandbox immediately catch any missing provider.

## Client-Side State Encryption

Standard Terraform state files store sensitive outputs and resource attributes in plaintext inside remote backends. OpenTofu supports native client-side encryption for both state and plan files. Combine a primary KMS key provider with a `fallback` block during key rotation:

```hcl
terraform {
  encryption {
    key_provider "aws_kms" "primary" {
      kms_key_id = "alias/opentofu-state-prod"
      region     = "eu-central-1"
    }

    method "aes_gcm" "default" {
      keys = key_provider.aws_kms.primary
    }

    state {
      method   = method.aes_gcm.default
      enforced = true
    }

    plan {
      method   = method.aes_gcm.default
      enforced = true
    }
  }
}
```

> [!IMPORTANT]
> Set `enforced = true` in production environments so OpenTofu refuses to read or write unencrypted state if someone accidentally invokes `tofu` against a misconfigured workspace.

## Early Evaluation for Multi-Environment Backends

Prior to OpenTofu 1.8, `backend` blocks could not reference `var` or `local` values, forcing teams to maintain duplicate `backend.tf` files or pass `-backend-config` flags manually. OpenTofu supports variables and locals inside `terraform.backend`, allowing a single Nix-driven `TF_VAR_env` value to parameterize state keys cleanly:

```hcl
variable "env" {
  type = string
}

terraform {
  backend "s3" {
    bucket  = "example-tofu-state"
    key     = "clusters/${var.env}/terraform.tfstate"
    region  = "eu-central-1"
    encrypt = true
  }
}
```

## Bridging OpenTofu Provisioning to NixOS Deployment

A standard production pattern uses OpenTofu for cloud primitives (VPCs, security groups, DNS records, block volumes, and base VMs) and hands off OS configuration to `nixos-anywhere` or `colmena` using `tofu output -json`.

```bash
#!/usr/bin/env bash
set -euo pipefail

tofu apply -auto-approve

host_ip=$(tofu output -raw edge_node_ipv4)

nix run github:nix-community/nixos-anywhere -- \
  --flake ".#edge-node-01" \
  "root@${host_ip}"
```

Keep cloud hardware and network topology in OpenTofu, and keep systemd units, firewall rules, and application packages inside your NixOS flake. Avoid mixing cloud-init bash scripts with NixOS activation; let `nixos-anywhere` kexec directly into the target NixOS closure.

## Migrating from Terraform to OpenTofu

When migrating an existing Nix-managed Terraform repository to OpenTofu:

1. **Verify State Compatibility**: State files from Terraform 1.5.x and earlier migrate directly to OpenTofu 1.6+. If the workspace already ran Terraform 1.6–1.9+, inspect any provider schema or `removed`/`import` block differences in a non-production workspace first.
2. **Swap the Nix Package**: Replace `pkgs.terraform.withPlugins` with `pkgs.opentofu.withPlugins` and remove `config.allowUnfree = true` if Terraform was the only unfree package.
3. **Check Provider Addresses**: Custom `mkProvider` derivations must use `registry.opentofu.org/...` or match the `source` declared in `required_providers`. OpenTofu resolves unqualified `hashicorp/aws` sources against `registry.opentofu.org` automatically when using `nixpkgs` providers.

## Failure Modes and Mitigations

### State Lockout from Misconfigured Encryption Keys

Deleting or revoking access to the KMS key or changing PBKDF2 passphrases without a `fallback` block renders existing remote state unreadable.

- **Fix**: Keep a secondary `key_provider` wrapped inside a `fallback` block during any KMS key rotation, run `tofu apply -refresh-only` to re-encrypt state under the new key, and only then remove the old key provider.

### `registry.opentofu.org` vs `registry.terraform.io` Source Mismatch

A custom `mkProvider` derivation with `provider-source-address = "registry.terraform.io/org/name"` fails offline resolution in OpenTofu if `.tf` files expect `registry.opentofu.org/org/name`.

- **Fix**: Explicitly set `source = "registry.opentofu.org/org/name"` or align `provider-source-address` in `mkProvider` with the exact address OpenTofu searches during `tofu init`.

### Concurrent CI Runs Failing on State Locks

Two pull requests or merges targeting the same environment fail immediately if the S3/DynamoDB or PostgreSQL backend lock is held.

- **Fix**: Pass `-lock-timeout=5m` in CI wrapper scripts, serialize per-environment `apply` jobs with workflow concurrency groups, and never pass `-lock=false` in automated pipelines.

## Related Topics

- [Managing Terraform Providers with Nix](01-terraform-providers-with-nix.md) for `mkProvider` and `terranix` patterns shared across Terraform and OpenTofu.
- [Multi-Cloud Deployment](05-multi-cloud-deployment.md) for orchestrating multi-provider topologies with NixOS targets.
