---
title: The Internal Developer Platform Pattern
---

# The Internal Developer Platform Pattern

An Internal Developer Platform (IDP) succeeds when product engineers can go from `git clone` to a tested, deployable service without filing infrastructure tickets or hand-crafting YAML/Ansible/Dockerfile snowflakes. Using NixOS and Nix flakes as the IDP substrate unifies local development environments, CI/CD build pipelines, preview VMs, and production hosts under a single evaluation graph—eliminating the "works in Docker on my laptop, fails in production" gap.

## Golden Paths as Composable Flake Modules

Instead of maintaining a central Wiki of setup instructions, the platform team publishes **golden paths** as a versioned Nix flake (`github:myorg/platform-flake`) built with `flake-parts`. Product repositories import that single input and inherit vetted defaults:

- **`devShells`**: Pinned compilers, linters, database CLIs, `pre-commit` hooks, and local service runners.
- **`nixosModules.service-standard`**: Standard `systemd` hardening (`DynamicUser`, `ProtectSystem = "strict"`), Prometheus `/metrics` scraping, OpenTelemetry log forwarding, and `sops-nix` secret wiring.
- **`templates`**: Scaffolding (`nix flake init -t github:myorg/platform-flake#go-service`) that generates a ready-to-build service repo in seconds.

```nix
# platform-flake/flake.nix (maintained by Platform Engineering)
{
  description = "MyOrg Internal Developer Platform";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    flake-parts.url = "github:hercules-ci/flake-parts";
    sops-nix.url = "github:Mic92/sops-nix";
  };

  outputs = inputs@{ flake-parts, ... }:
    flake-parts.lib.mkFlake { inherit inputs; } {
      systems = [ "x86_64-linux" "aarch64-linux" "aarch64-darwin" ];

      flake = {
        nixosModules = {
          service-base = import ./modules/nixos/service-base.nix;
          observability = import ./modules/nixos/observability.nix;
        };

        templates.go-service = {
          path = ./templates/go-service;
          description = "Standard Go HTTP service with NixOS module and CI checks";
        };
      };

      perSystem = { pkgs, ... }: {
        formatter = pkgs.nixfmt-rfc-style;
        packages.idp-cli = pkgs.callPackage ./pkgs/idp-cli.nix { };
      };
    };
}
```

A product team's repository consumes the platform flake cleanly:

```nix
# service-orders/flake.nix (maintained by Product Team)
{
  inputs = {
    platform.url = "github:myorg/platform-flake/v2.4.0";
    nixpkgs.follows = "platform/nixpkgs";
  };

  outputs = { self, platform, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
      ordersPkg = pkgs.buildGoModule {
        pname = "orders-api";
        version = "1.0.0";
        src = ./.;
        vendorHash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
      };
    in
    {
      packages.${system}.default = ordersPkg;

      nixosModules.default = { ... }: {
        imports = [ platform.nixosModules.service-base ];
        myOrg.services.orders-api = {
          enable = true;
          package = ordersPkg;
          port = 8080;
        };
      };

      checks.${system}.integration = import ./tests/integration.nix {
        inherit pkgs;
        serviceModule = self.nixosModules.default;
      };
    };
}
```

> [!IMPORTANT]
> Enforce `nixpkgs.follows = "platform/nixpkgs"` in product flakes. Without `follows`, each service repo pins a separate `nixpkgs` revision, causing massive closure duplication in the shared binary cache and inconsistent OpenSSL/glibc versions across the fleet.

## Self-Service Ephemeral Environments and MicroVMs

Developer productivity stalls when testing infrastructure changes requires waiting 20 minutes for a cloud staging deploy. Because NixOS configurations are pure functions, the IDP can instantiate full multi-node topologies locally or on shared dev servers using `nixosTest` (QEMU-based integration tests) or lightweight `microvm.nix` instances (see [MicroVMs and Virtualisation](10-microvms-and-virtualisation.md)).

- **Local integration testing**: `nix build .#checks.x86_64-linux.integration` boots the exact production NixOS service module alongside a real PostgreSQL instance and runs `curl`/API assertions in under 30 seconds.
- **PR Preview Environments**: CI builds the PR's NixOS closure, pushes it to the binary cache, and triggers a thin Proxmox/cloud VM or microVM to switch to that store path—giving reviewers an isolated live URL per pull request.

## Shared Binary Cache and Remote Build Infrastructure

An IDP without a fast binary cache forces every laptop and CI job to compile dependencies from scratch, destroying adoption. Production Nix IDPs pair:

1. **A shared binary cache** (`attic` or `harmonia` backed by S3/R2 object storage) with write access restricted to CI builders and read access granted to all developer workstations and fleet hosts.
2. **Dedicated Linux remote builders** (`x86_64-linux` and `aarch64-linux`) so macOS (`aarch64-darwin`) developers can build Linux container images and NixOS VM closures seamlessly via `nix.buildMachines`.

```nix
# Excerpt distributed via platform-flake to developer Nix configurations
{
  nix.settings = {
    substituters = [
      "https://cache.nixos.org"
      "https://cache.internal.myorg.net"
    ];
    trusted-public-keys = [
      "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
      "cache.internal.myorg.net-1:BASE64_PUBLIC_KEY_HERE="
    ];
    netrc-file = "/etc/nix/netrc";
  };
}
```

## Policy-as-Code and Admission Gates via `nix flake check`

Instead of enforcing compliance through post-deployment scanners that page engineers after a bad release, encode platform invariants directly into NixOS module assertions and `checks`:

```nix
# modules/nixos/service-base.nix
{ config, lib, ... }:
{
  assertions = [
    {
      assertion = !config.services.openssh.settings.PasswordAuthentication;
      message = "Platform policy violation: SSH password authentication must remain disabled.";
    }
    {
      assertion = config.networking.firewall.enable;
      message = "Platform policy violation: host firewall must be enabled.";
    }
  ];
}
```

CI runs `nix flake check --all-systems` on every pull request. Any host or service module that violates an assertion fails evaluation immediately before any artifact is built or deployed.

## Governance Boundaries: Platform Team vs. Product Teams

| Responsibility | Platform Team Owns | Product Team Owns |
| :--- | :--- | :--- |
| Base OS, kernel, firewall, SSH, `nixpkgs` pin | Yes (`platform-flake`) | Consumes via `inputs.platform` |
| Binary cache, CI builders, OpenTofu VPC/cluster | Yes | Uses transparently |
| Service derivation, runtime flags, app secrets | Provides template & `sops-nix` pattern | Yes (in service repo) |
| Production rollout cadence | Provides `colmena` / GitOps pipeline | Triggers per-service promotion |

> [!TIP]
> Version `platform-flake` with semantic tags (`v2.4.0`) and automate weekly `flake.lock` bump PRs (via Renovate or GitHub Actions) against product repositories. Never point product teams at `main` of `platform-flake`—an unannounced breaking module rename will break dozens of teams simultaneously.

## Failure Modes and Scaling Traps

- **Monolithic evaluation bottleneck**: Putting 500 microservices and 200 NixOS hosts into a single giant `flake.nix` causes `nix eval` to consume tens of gigabytes of RAM and minutes of CPU time on every PR. Split into a `platform-flake` (shared modules + tooling) and per-domain/per-service flakes, or evaluate hosts selectively using `flake-parts` lazy attributes (see [Monorepo Strategies](02-monorepo-strategies.md)).
- **Leaky module abstractions**: Wrapping every upstream `services.nginx` or `systemd.services` option in custom `myOrg.*` options creates a maintenance bottleneck whenever a product team needs one extra flag. Expose `myOrg.*` only for opinionated invariants (logging, metrics, TLS) and leave standard `nixpkgs` options open for override.
- **Impure `builtins.getEnv` or unpinned `fetchTarball`**: Allowing product flakes to rely on `--impure` evaluation breaks cache hits across developers and CI. Enforce pure evaluation (`--no-allow-import-from-derivation` where possible) in CI admission checks.
- **Unbounded binary cache growth**: Without a garbage-collection retention policy on `attic` / S3 (`--delete-older-than 30d` excluding currently deployed closure roots), PR preview builds will balloon object storage costs. Pin active production closures as GC roots before sweeping old cache objects.
