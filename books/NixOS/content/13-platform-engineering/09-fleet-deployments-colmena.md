---
title: Fleet Deployments with Colmena
---

# Fleet Deployments with Colmena

Colmena is a stateless, Nix-native deployment tool designed for managing fleets of NixOS machines in parallel. Instead of maintaining an imperative inventory database or running heavyweight agents on target hosts, Colmena evaluates a single Nix expression—called a **hive**—locally, builds system closures in parallel (locally or via remote builders), pushes closures over SSH, and invokes `switch-to-configuration` across nodes concurrently.

## Hive Architecture and Flake Integration

A Colmena hive defines shared defaults (`defaults`), global Nixpkgs/evaluation metadata (`meta`), and per-node NixOS configurations. When invoked from a Nix flake, Colmena reads the `colmena` or `colmenaHive` flake output. Using `colmena.lib.makeHive` ensures `nix flake check` and `colmena` share the exact same pinned inputs.

```nix
# flake.nix
{
  description = "Production NixOS Fleet";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
    colmena.url = "github:zhaofengli/colmena";
    sops-nix = {
      url = "github:Mic92/sops-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, colmena, sops-nix, ... }:
    let
      system = "x86_64-linux";
    in {
      colmenaHive = colmena.lib.makeHive {
        meta = {
          nixpkgs = import nixpkgs { inherit system; };
          # Optional: override nixpkgs per node for mixed architectures
          nodeNixpkgs = {
            edge-arm-01 = import nixpkgs { system = "aarch64-linux"; };
          };
          specialArgs = {
            inherit sops-nix;
          };
        };

        defaults = { pkgs, ... }: {
          imports = [
            sops-nix.nixosModules.sops
            ./modules/base.nix
          ];
          deployment = {
            targetUser = "deploy";
            privilegeEscalationCommand = [ "sudo" "-H" "--" ];
            replaceUnknownProfiles = true;
          };
        };

        canary-01 = {
          deployment = {
            targetHost = "10.20.1.10";
            tags = [ "canary" "api" ];
          };
          imports = [ ./hosts/canary-01.nix ];
        };

        prod-api-01 = {
          deployment = {
            targetHost = "10.20.2.11";
            tags = [ "prod" "api" ];
          };
          imports = [ ./hosts/prod-api-01.nix ];
        };

        edge-arm-01 = {
          deployment = {
            targetHost = "10.20.3.20";
            tags = [ "edge" "arm64" ];
            # Build directly on the aarch64 host if no local binfmt/remote builder exists
            buildOnTarget = true;
          };
          imports = [ ./hosts/edge-arm-01.nix ];
        };
      };
    };
}
```

> [!NOTE]
> `deployment.replaceUnknownProfiles = true;` permits Colmena to replace a system profile that was previously updated manually via `nixos-rebuild`. Keep this `true` for fleet-managed hosts, or `false` if operators must be prevented from overwriting ad-hoc local recovery states.

## Tagging, Selection, and Phased Rollouts

Never push an unverified change to an entire fleet in one command. Colmena's `--on` selector supports node names, glob patterns, and `@tag` filters so rollouts progress through rings:

```bash
# 1. Dry-run activation on the canary ring
colmena apply dry-activate --on @canary

# 2. Deploy to canary nodes and retain local build result symlinks
colmena apply switch --on @canary --keep-result

# 3. Verify health across the canary ring before proceeding
colmena exec --on @canary -- systemctl is-system-running

# 4. Roll out to production API nodes with bounded SSH concurrency
colmena apply switch --on @api --parallel 4
```

### Activation Goals

Colmena maps directly to NixOS activation goals:
- `colmena apply switch`: Builds, copies, sets the bootloader default, and activates immediately.
- `colmena apply boot`: Builds, copies, and sets the bootloader default without live activation—ideal for major `glibc`, `systemd`, or kernel upgrades followed by a coordinated rolling reboot.
- `colmena apply test`: Activates live without modifying bootloader entries; a reboot reverts to the prior generation.
- `colmena apply dry-activate`: Prints unit transitions without mutating system state.
- `colmena build`: Evaluates and builds closures without SSHing to target hosts, useful in CI pipelines.

## Secret Distribution with `deployment.keys`

Colmena provides a built-in `deployment.keys` mechanism that uploads secrets over SSH into a `tmpfs` directory (default `/run/keys`) during deployment, avoiding `/nix/store` exposure entirely.

```nix
{
  deployment.keys."api-tls.key" = {
    # Evaluated locally at deploy time; never enters /nix/store
    keyFile = ./secrets/prod-api-01-tls.key;
    destDir = "/run/keys";
    user = "nginx";
    group = "nginx";
    permissions = "0400";
    # Upload before systemd units restart during activation
    uploadAt = "pre-activation";
  };

  services.nginx.virtualHosts."api.internal".sslCertificateKey = "/run/keys/api-tls.key";

  # Ensure nginx waits until Colmena finishes writing keys
  systemd.services.nginx = {
    after = [ "api-tls.key-key.service" ];
    wants = [ "api-tls.key-key.service" ];
  };
}
```

> [!WARNING]
> Keys uploaded with `deployment.keys` live in `/run/keys` (`tmpfs`) and are **not** persisted across reboots unless `destDir` points to persistent disk or the host is re-deployed. For unattended reboots (e.g., power recovery or autoscaling), prefer [sops-nix](../05-services-and-security/02-sops-nix.md) or [agenix](../05-services-and-security/03-agenix.md), which decrypt from persistent disk at boot.

For dynamic secrets fetched from a vault at deploy time, `keyCommand` executes locally on the operator/CI machine and streams stdout to the target:

```nix
{
  deployment.keys."db-password" = {
    keyCommand = [ "op" "read" "op://Production/Postgres/password" ];
    user = "postgres";
    permissions = "0400";
  };
}
```

## Heterogeneous Architectures and Binary Caches

When deploying to `aarch64-linux` hosts from an `x86_64-linux` workstation or CI runner, you have three options:
1. **Remote builder**: Configure `nix.buildMachines` on the deployer so Nix offloads `aarch64-linux` derivations transparently.
2. **Target-side build**: Set `deployment.buildOnTarget = true;` on the node. Colmena copies the `.drv` to the target and runs `nix-store --realise` there.
3. **Binary cache pre-population**: Build all closures in CI (`colmena build`), push them to an internal cache (such as Harmonia or S3), and let targets pull pre-built paths during `colmena apply`.

## Operational Commands for Fleet Inspection

```bash
# Run an ad-hoc diagnostic command across all tagged nodes in parallel
colmena exec --on @prod -- "uptime && df -h /boot /nix"

# Evaluate node configurations without building derivations
colmena eval -E '{ nodes, ... }: builtins.attrNames nodes'

# Upload only keys without rebuilding the full NixOS closure
colmena upload-keys --on @api
```

## Failure-Mode Analysis

| Failure Mode | Root Cause | Symptom | Resolution |
| :--- | :--- | :--- | :--- |
| Partial fleet failure mid-rollout | One host unreachable or `switch-to-configuration` fails on a single node | Remaining nodes complete; failed node stays on prior generation | Fix the failing node's config or connectivity and re-run `colmena apply --on <node>` |
| Service starts before `deployment.keys` exists | Missing systemd `after`/`wants` dependency on `<name>-key.service` | Service crashes with `ENOENT` reading `/run/keys/<name>` | Add `after = [ "<name>-key.service" ];` and `wants = [ "<name>-key.service" ];` |
| Secrets disappear after host reboot | `deployment.keys` defaults to `/run/keys` (`tmpfs`) | Services fail to start after unattended reboot | Switch boot-critical secrets to `sops-nix`/`agenix`, or run `colmena upload-keys` in post-boot automation |
| SSH connection exhaustion on large fleets | Default parallelism opens too many concurrent SSH sessions to bastion/hosts | `ssh_exchange_identification` or `Connection reset by peer` | Bound concurrency with `--parallel 5` and configure `ControlMaster auto` in `~/.ssh/config` |
| Evaluation OOM on deployer | Evaluating 50+ distinct `nixpkgs` instances (`nodeNixpkgs` per host) | `colmena` process killed by OOM killer during evaluation | Share a single `meta.nixpkgs` across homogeneous nodes instead of per-node `import nixpkgs` |
