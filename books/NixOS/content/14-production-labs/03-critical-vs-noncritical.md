---
title: Critical vs Non-Critical Hives
---

# Critical vs Non-Critical Hives

Deploying an entire NixOS fleet in a single undifferentiated batch turns routine package updates into fleet-wide outage risks. A broken systemd unit, an upstream kernel regression, or a misconfigured firewall rule can take down your binary cache, identity provider, bastion host, and worker nodes all at once—leaving you unable to rebuild or push a fix because the build infrastructure itself is offline.

Partitioning your fleet into **Critical** and **Non-Critical** hives bounds the blast radius of every deployment and lets each tier operate at the cadence, pinning policy, and rollback strictness appropriate to its role.

## Blast-Radius Partitioning in Fleet Management

Classify every machine into one of two tiers based on **recovery impact** and **statefulness**:

| Dimension | Critical Hive (`@critical`) | Non-Critical Hive (`@non-critical`) |
| :--- | :--- | :--- |
| **Example Roles** | Binary cache (Harmonia/Attic), Hydra/CI coordinator, bastion/VPN hub, DNS/PKI, primary PostgreSQL | Ephemeral build agents, GitHub/Buildkite runners, stateless web workers, staging nodes |
| **Nixpkgs Channel** | Pinned stable release (`nixos-25.11` / `nixos-26.05`) with tested security backports | `nixos-unstable` or weekly `flake.lock` bumps |
| **Deployment Trigger** | Manual approval + canary validation + health-check gate | Automated CI rollout on merge to `main` |
| **Rollback Strategy** | `deploy-rs` magic rollback or Colmena `switch` with post-activation probes | Stateless re-provision (`nixos-anywhere` / `disko`) or reboot to previous generation |
| **Storage & State** | Persistent ZFS/Btrfs with snapshots and off-site backups (PITR/Restic) | Impermanent root (`tmpfs`) + aggressive `nix.gc` |

> [!IMPORTANT]
> If a host must be healthy for you to **build, sign, or reach** other hosts during an incident (your VPN gateway, DNS resolver, SSH bastion, or binary cache), it belongs in the **Critical** hive—even if its CPU load is tiny.

## Implementing Tiered Hives in Colmena and Flakes

Colmena natively supports grouping hosts with `deployment.tags` and assigning independent `nixpkgs` inputs per node via `meta.nodeNixpkgs`. This lets you manage both tiers from a single `flake.nix` while enforcing different update cadences and deployment commands.

```nix
# flake.nix
{
  inputs = {
    nixpkgs-stable.url = "github:NixOS/nixpkgs/nixos-25.11";
    nixpkgs-unstable.url = "github:NixOS/nixpkgs/nixos-unstable";
    colmena.url = "github:zhaofengli/colmena";
  };

  outputs = { self, nixpkgs-stable, nixpkgs-unstable, colmena }:
    let
      mkNodePkgs = input: system: import input { inherit system; };
    in
    {
      colmenaHive = colmena.lib.makeHive {
        meta = {
          nixpkgs = mkNodePkgs nixpkgs-stable "x86_64-linux";
          nodeNixpkgs = {
            runner01 = mkNodePkgs nixpkgs-unstable "x86_64-linux";
            runner02 = mkNodePkgs nixpkgs-unstable "x86_64-linux";
          };
        };

        defaults = {
          imports = [ ./modules/common.nix ];
        };

        # --- Critical Hive ---
        bastion01 = {
          deployment = {
            targetHost = "bastion01.internal";
            tags = [ "critical" "edge" ];
          };
          imports = [ ./hosts/bastion01/default.nix ];
        };

        cache01 = {
          deployment = {
            targetHost = "cache01.internal";
            tags = [ "critical" "cache" ];
          };
          imports = [ ./hosts/cache01/default.nix ];
        };

        # --- Non-Critical Hive ---
        runner01 = {
          deployment = {
            targetHost = "runner01.internal";
            tags = [ "non-critical" "runners" ];
          };
          imports = [ ./hosts/runner01/default.nix ];
        };

        runner02 = {
          deployment = {
            targetHost = "runner02.internal";
            tags = [ "non-critical" "runners" ];
          };
          imports = [ ./hosts/runner02/default.nix ];
        };
      };
    };
}
```

### Targeted Rollout Workflows

With tags in place, CI pipelines and operators never run an unscoped `colmena apply`:

```bash
# Routine CI: update only non-critical workers and runners
colmena apply --on @non-critical

# Canary check on a single critical node using dry-activate first
colmena apply --on cache01 dry-activate

# Explicit critical deployment after canary + backup verification
colmena apply --on @critical --parallel 1
```

Setting `--parallel 1` on `@critical` ensures that if the first critical host fails activation or fails a post-deploy health check, Colmena halts before touching the remaining critical nodes.

## Divergent Operational Policies per Tier

### Health Checks and Automatic Rollback

On non-critical workers, a failed `switch` is cheap: you can drain the runner and re-image it in minutes. On critical hosts, a broken network or SSH config can sever management access. Pair critical deployments with:

- **Pre-deploy `nixosTest` gates**: Run an integration VM test in `checks.x86_64-linux` that boots the critical role (e.g., `cache01` with Harmonia + Nginx + WireGuard) and verifies HTTP `200` on `/nix-cache-info` before `colmena apply --on @critical` is permitted.
- **Canary + Magic Rollback**: If using `deploy-rs` for critical nodes, its `autoRollback = true` and `magicRollback = true` (default) automatically revert the system profile within `confirmTimeout` (default `30s`) if the controller loses SSH connectivity to the target after activation.

### Independent Lockfile Promotion

Using two flake inputs (`nixpkgs-stable` and `nixpkgs-unstable`) allows you to run `nix flake update nixpkgs-unstable` in an automated weekly PR to refresh developer runners and CI agents while holding `nixpkgs-stable` fixed until security advisories or scheduled maintenance windows require a bump:

```bash
# Update only the non-critical channel input
nix flake update nixpkgs-unstable
```

## Failure Modes and Anti-Patterns

### Hidden Cross-Tier Dependencies

A frequent failure mode occurs when a host tagged `non-critical` silently sits in the critical path—for example, a staging reverse proxy that also routes internal ACME DNS-01 challenges, or a build runner that hosts the only copy of an internal Git mirror. Map runtime dependencies explicitly: if any `@critical` service depends on a host at boot or during incident recovery, promote that host to `@critical`.

### Configuration Drift Between Tiers

Running `nixpkgs-unstable` on non-critical hosts and `nixpkgs-stable` on critical hosts means module option names or systemd service behaviors can diverge across the two inputs. Avoid sharing complex, version-sensitive service overrides across both `nixpkgs` trees without testing both in `nix flake check`. Keep `modules/common.nix` minimal so it evaluates cleanly against both inputs.

### Unbounded `colmena apply` in Operator Muscle Memory

If an operator runs `colmena apply` without `--on`, Colmena targets **every** node in the hive, bypassing your critical/non-critical boundary. Enforce `--on` in your CI scripts and wrap interactive usage in a `justfile` or shell wrapper that requires an explicit tier argument (`just deploy non-critical` or `just deploy critical <host>`).
