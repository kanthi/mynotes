---
title: '10. Project: NixOS Monorepo Build Farm & Attic/Harmonia Binary Cache'
---

# Project: NixOS Monorepo Build Farm & Attic/Harmonia Binary Cache

A monorepo containing dozens of NixOS host configurations, custom packages, and integration tests quickly outgrows single-machine evaluation and building. Combining a distributed NixOS **remote build farm** with a self-hosted binary cache (**Harmonia** for zero-copy local store serving, or **Attic** for chunked, S3-backed multi-tenant caching) eliminates redundant builds across developer workstations and CI runners.

## Build Farm and Cache Topology

A production Nix build architecture separates three concerns:

1. **Evaluators / CI Coordinators**: Evaluate flake outputs (`nix eval`, `nix-fast-build`) and dispatch derivation builds over `ssh-ng://` to builders matching the target `system` and `requiredSystemFeatures`.
2. **Remote Builders**: Ephemeral or dedicated NixOS hosts running `nix-daemon` with isolated build sandboxes (`sandbox = true`), NVMe scratch storage, and restricted SSH keys (`ForceCommand`).
3. **Binary Cache (Harmonia vs. Attic)**:
   - **Harmonia**: Lightweight Rust HTTP server that serves directly from `/nix/store` on a builder or cache host without copying NARs into a separate storage tier. Ideal for single-node or shared-storage build servers.
   - **Attic**: Full-featured binary cache with content-defined NAR chunking (deduplicating shared files across closures), PostgreSQL metadata, S3/MinIO object storage, JWT write tokens, and automatic garbage collection. Ideal for multi-runner CI and distributed teams.

## Configuring Distributed Remote Builders

### Provisioning the Builder Host

Configure each NixOS builder with a dedicated `nix-builder` user, restricted SSH authorized keys, and tuned `nix.settings` so builds cannot exhaust memory or disk:

```nix
# hosts/builder-01/default.nix
{ pkgs, ... }:

{
  users.users.nix-builder = {
    isNormalUser = true;
    createHome = false;
    openssh.authorizedKeys.keys = [
      # Restrict key to nix-daemon --stdio; disable port/X11/agent forwarding
      ''restrict,command="nix-daemon --stdio" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI... ci-coordinator''
    ];
  };

  nix.settings = {
    trusted-users = [ "root" "nix-builder" ];
    max-jobs = "auto";
    cores = 0; # Use all available cores per build
    sandbox = true;
    # Trigger GC automatically when free space drops below 20 GiB
    min-free = 20 * 1024 * 1024 * 1024;
    max-free = 80 * 1024 * 1024 * 1024;
    # Sign built store paths automatically if serving directly via Harmonia
    secret-key-files = [ "/run/secrets/nix-cache-priv.key" ];
  };

  # Enable binfmt_misc if this x86_64 host also emulates aarch64-linux
  boot.binfmt.emulatedSystems = [ "aarch64-linux" ];
}
```

### Configuring Client / CI Coordinator Dispatch

Generate signing keys once on a secure host and distribute the public key to all clients:

```bash
nix-store --generate-binary-cache-key cache.internal.example \
  nix-cache-priv.key nix-cache-pub.key
```

On the CI coordinator (or developer workstation), declare the builders in `nix.buildMachines`:

```nix
# modules/build-clients.nix
{ ... }:

{
  nix.distributedBuilds = true;
  nix.extraOptions = ''
    builders-use-substitutes = true
  '';

  nix.buildMachines = [
    {
      hostName = "builder-01.internal.example";
      protocol = "ssh-ng";
      sshUser = "nix-builder";
      sshKey = "/run/secrets/ci-builder-ed25519";
      systems = [ "x86_64-linux" "aarch64-linux" ];
      maxJobs = 16;
      speedFactor = 2;
      supportedFeatures = [ "nixos-test" "benchmark" "big-parallel" "kvm" ];
    }
  ];
}
```

> [!TIP]
> Setting `builders-use-substitutes = true` lets remote builders fetch upstream `cache.nixos.org` dependencies directly over HTTPS instead of forcing the coordinator to upload hundreds of megabytes of inputs over SSH.

## Deploying Harmonia and Attic on NixOS

### Option A: Zero-Copy Serving with Harmonia

When the builder host itself acts as the binary cache, `services.harmonia` streams NARs directly from `/nix/store` behind Nginx with TLS:

```nix
# hosts/builder-01/harmonia.nix
{ ... }:

{
  services.harmonia = {
    enable = true;
    signKeyPaths = [ "/run/secrets/nix-cache-priv.key" ];
    settings = {
      bind = "127.0.0.1:5000";
      priority = 30;
    };
  };

  services.nginx = {
    enable = true;
    recommendedTlsSettings = true;
    recommendedProxySettings = true;
    virtualHosts."cache.internal.example" = {
      enableACME = true;
      forceSSL = true;
      locations."/" = {
        proxyPass = "http://127.0.0.1:5000";
        extraConfig = ''
          proxy_buffering off;
        '';
      };
    };
  };
}
```

### Option B: Chunked S3-Backed Caching with Attic

For multi-runner CI fleets where builders are ephemeral, deploy `services.atticd` backed by PostgreSQL and an S3-compatible bucket:

```nix
# hosts/cache-01/attic.nix
{ ... }:

{
  services.postgresql = {
    enable = true;
    ensureDatabases = [ "atticd" ];
    ensureUsers = [{
      name = "atticd";
      ensureDBOwnership = true;
    }];
  };

  services.atticd = {
    enable = true;
    # Contains ATTIC_SERVER_TOKEN_RS256_SECRET_BASE64 and AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY
    environmentFile = "/run/secrets/atticd.env";
    settings = {
      listen = "127.0.0.1:8080";
      database.url = "postgresql:///atticd?host=/run/postgresql";
      storage = {
        type = "s3";
        region = "us-east-1";
        bucket = "nix-binary-cache-prod";
        endpoint = "https://s3.internal.example";
      };
      chunking = {
        nar-size-threshold = 65536; # 64 KiB
        min-size = 16384;
        avg-size = 65536;
        max-size = 262144;
      };
      garbage-collection = {
        interval = "12 hours";
        default-retention-period = "30 days";
      };
    };
  };
}
```

## Monorepo CI/CD Integration and Pre-Build Closure Sweeps

In a monorepo, evaluating and building every host and package sequentially is slow. Use `nix-fast-build` to evaluate flake outputs across all CPU cores, build them across the remote farm, and push results to Attic in one pipeline:

```bash
#!/usr/bin/env bash
set -euo pipefail

# 1. Authenticate Attic CLI using CI token
attic login prod https://cache.internal.example "$ATTIC_CI_TOKEN"
attic use prod:monorepo

# 2. Evaluate and build all checks, packages, and NixOS toplevels in parallel
nix-fast-build \
  --flake ".#checks.x86_64-linux" \
  --skip-cached \
  --attic-cache "prod:monorepo"

# 3. Build and push all NixOS host configurations
for host in $(nix eval --json .#nixosConfigurations --apply builtins.attrNames | jq -r '.[]'); do
  out_path="$(nix build --no-link --print-out-paths ".#nixosConfigurations.${host}.config.system.build.toplevel")"
  attic push prod:monorepo "$out_path"
done
```

Wire the cache into the monorepo's `flake.nix` so developers and deployment tools (`nixos-rebuild`, `colmena`, `deploy-rs`) automatically pull pre-built closures:

```nix
# flake.nix
{
  nixConfig = {
    extra-substituters = [ "https://cache.internal.example/monorepo" ];
    extra-trusted-public-keys = [ "monorepo:AbCdEfGhIjKlMnOpQrStUvWxYz0123456789ABCDEFG=" ];
  };
}
```

> [!NOTE]
> Users who are not in `nix.settings.trusted-users` will be prompted to accept `nixConfig` substituters interactively unless `--accept-flake-config` is passed or the substituter is declared globally in `/etc/nixos/configuration.nix`.

## Cache Retention, Signing Rotation, and Failure-Mode Analysis

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| **Negative `narinfo` cache blocks fresh builds** | Nix caches `404` responses from substituters for `narinfo-cache-negative-ttl` (default `3600` seconds). If a client checks before CI finishes pushing, it skips the cache for an hour. | Lower `narinfo-cache-negative-ttl = 60` on developer machines and pass `--option narinfo-cache-negative-ttl 0` in deployment scripts. |
| **Harmonia serves `404` after builder GC** | `nix-collect-garbage` on the builder deletes store paths while clients still expect them. | Add GC roots (`--out-link`) for active release branches on Harmonia hosts, or migrate to Attic with time-based retention (`default-retention-period`). |
| **SSH-ng connection or FD exhaustion** | High `--max-jobs` across many CI jobs opens hundreds of concurrent `ssh-ng` sessions to one builder. | Cap `maxJobs` per builder in `nix.buildMachines`, enable SSH `ControlMaster` multiplexing, and raise `DefaultLimitNOFILE` on the builder's `sshd.service`. |
| **Key rotation breaks existing deployments** | Replacing `nix-cache-priv.key` removes trust for older signed paths still in the cache. | Append the new public key to `trusted-public-keys` across all hosts *before* switching the signing key; keep the old public key until the retention window expires. |
| **Builder disk fills during massive closures** | A single huge build (e.g., Chromium or LLVM) exceeds `min-free` mid-build before GC runs. | Monitor `/nix/store` utilization with Prometheus `node_exporter`, keep `min-free` above the largest expected build closure, and run `nix-store --optimise` on a systemd timer. |
