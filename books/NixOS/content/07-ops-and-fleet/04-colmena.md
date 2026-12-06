---
title: Colmena
---

# Colmena

When a fleet grows past a handful of servers, deploying nodes one by one with `nixos-rebuild` or sequential SSH loops becomes slow and error-prone. Each host evaluates `nixpkgs` independently, duplicating work and making fleet-wide rollouts (`@canary` first, then `@prod`) tedious to coordinate.

**Colmena** is a parallel NixOS fleet orchestrator built around a single **Hive** configuration. It evaluates all target nodes concurrently using `nix-eval-jobs`, builds closures on your workstation or on the targets, pushes them over SSH in parallel, and provides tag-based targeting, rolling deployments, and ad-hoc remote command execution (`colmena exec`).

![Colmena Hive Architecture and Parallel Fleet Push](../../images/diagram-nix-colmena-hive.svg)

## Hive structure in a flake

Colmena reads the `colmenaHive` (or legacy `colmena`) output from your `flake.nix`. A Hive consists of `meta` (shared `nixpkgs` and `specialArgs`), `defaults` (shared modules across all nodes), and per-node definitions carrying a `deployment` attribute set:

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    colmena = {
      url = "github:zhaofengli/colmena";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, colmena, ... }: {
    colmenaHive = colmena.lib.makeHive {
      meta = {
        nixpkgs = import nixpkgs { system = "x86_64-linux"; };
        # Override nixpkgs per host architecture when managing mixed fleets
        nodeNixpkgs = {
          edge-arm-01 = import nixpkgs { system = "aarch64-linux"; };
        };
        specialArgs = { inherit self; };
      };

      defaults = { pkgs, ... }: {
        imports = [ ./modules/common.nix ];
        deployment = {
          targetUser = "deploy";
          privilegeEscalationCommand = [ "sudo" "-H" "--" ];
          replaceUnknownProfiles = true;
        };
      };

      canary-01 = {
        imports = [ ./hosts/canary-01/configuration.nix ];
        deployment = {
          targetHost = "10.20.0.10";
          tags = [ "web" "canary" ];
        };
      };

      web-01 = {
        imports = [ ./hosts/web-01/configuration.nix ];
        deployment = {
          targetHost = "10.20.0.11";
          tags = [ "web" "prod" ];
        };
      };

      web-02 = {
        imports = [ ./hosts/web-02/configuration.nix ];
        deployment = {
          targetHost = "10.20.0.12";
          tags = [ "web" "prod" ];
        };
      };
    };
  };
}
```

> [!TIP]
> If you already maintain `self.nixosConfigurations` for `nixos-rebuild` or `nixos-anywhere`, you can still expose both outputs from the same `flake.nix`—either by importing the same host modules into `colmenaHive` or by inspecting `self.colmenaHive.nodes` directly.

## Tag-based rollouts and parallel execution

Colmena's `--on` flag accepts node names, globs, and `@tag` selectors, making staged canary deployments a two-step command:

```bash
# 1. Build all web nodes without touching production
nix run github:zhaofengli/colmena -- build --on @web

# 2. Push to canary first and verify health
nix run github:zhaofengli/colmena -- apply --on @canary

# 3. Roll out to production in parallel (4 hosts at a time)
nix run github:zhaofengli/colmena -- apply --on '@web & !@canary' --parallel 4
```

You can also choose the activation goal and run ad-hoc fleet diagnostics without leaving Colmena:

```bash
# Stage kernel/bootloader updates for the next maintenance reboot
colmena apply boot --on @prod

# Activate changes in RAM without adding a boot entry (reverts on reboot)
colmena apply test --on canary-01

# Run an operational check across all database nodes in parallel
colmena exec --on @db -- systemctl is-active postgresql
```

## Secret injection: `deployment.keys` vs `sops-nix`

Colmena includes a built-in `deployment.keys` option that uploads local secret files over SSH directly into `/run/keys/` (tmpfs) on the target host without ever placing them in `/nix/store`:

```nix
{
  deployment.keys."api.env" = {
    keyCommand = [ "pass" "show" "prod/api-env" ];
    user = "api";
    group = "api";
    permissions = "0400";
    uploadAt = "pre-activation";
  };
}
```

While `deployment.keys` is convenient for small teams, it requires the operator's workstation or CI runner to hold decryption access to every secret at deploy time. For GitOps workflows where secrets are encrypted at rest in Git and decrypted on the host using its SSH/age key (even across unattended reboots), prefer `sops-nix` or `agenix`.

> [!WARNING]
> If a host reboots without a `colmena apply`, secrets uploaded solely via `deployment.keys` vanish because `/run/keys` is a `tmpfs` mount. Systemd services depending on those keys will fail to start until `colmena upload-keys` or `colmena apply` runs, unless you pair them with a persistent secret store.

## `colmena` vs `deploy-rs`

| Capability | Colmena | `deploy-rs` |
| :--- | :--- | :--- |
| **Parallel evaluation & push** | Native (`nix-eval-jobs` + `--parallel`) | Sequential per invocation (wrap in CI matrix) |
| **Tag & set-algebra filtering** | Native (`--on '@web & !@canary'`) | Node/profile name selection only |
| **Automatic SSH lockout rollback** | No built-in `magicRollback` watchdog | Built-in `magicRollback` + `autoRollback` |
| **Non-root app profiles** | System profile only (`nixos-rebuild` model) | Arbitrary `profiles.<name>` with custom `user` |
| **Ad-hoc fleet commands** | Native (`colmena exec`) | Out of scope (use `pdsh` / SSH) |

Use **Colmena** when managing homogeneous or tagged NixOS fleets (`10-200+` hosts) where parallel evaluation, tag selection, and `colmena exec` matter most. Use **`deploy-rs`** when modifying risky firewall/network configs remotely (`magicRollback`) or deploying unprivileged multi-profile applications.

## Failure modes and guardrails

| Failure Mode | Root Cause | Prevention |
| :--- | :--- | :--- |
| Workstation OOMs during `colmena apply` on 50+ nodes | `nix-eval-jobs` spawns one evaluator per CPU core across large closures | Cap concurrent evaluation with `--eval-node-limit 4`. |
| `colmena apply` aborts with "unmanaged profile" | Host was previously deployed with `nixos-rebuild` | Set `deployment.replaceUnknownProfiles = true;` in `defaults` once you commit to Colmena. |
| SSH connections drop under `--parallel 20` | OpenSSH `MaxStartups` or `ControlMaster` socket limits on bastion/targets | Keep `--parallel` between `4` and `8`, or tune `MaxStartups` in `sshd_config`. |
| Service fails on reboot after `deployment.keys` deploy | `/run/keys` is ephemeral `tmpfs` and keys are only pushed during `colmena apply` | Use `sops-nix` / `agenix` for services that must start unattended after a power cycle. |
| `sudo` hangs waiting for password | `targetUser` lacks `NOPASSWD` sudo for `switch-to-configuration` | Grant `NOPASSWD` to `deploy` or pass `--sudo-password` interactively during manual runs. |

## Bootstrap before fleet management

Fleet tools such as Colmena manage declared configurations across already reachable hosts; they do not remove the bootstrap problem. Establish a working NixOS host, SSH access, host identity, and an initial recovery route before moving it into the deployment inventory. Then keep node definitions and deployment keys separate from application secrets, target a canary first, and confirm a generation remains available for rollback. For new cloud machines, pair fleet management with a provisioning step that creates the VM and installs the first system generation. Field examples: [Colmena on a NixOS home server](https://log.pfad.fr/2025/fde-nixos-colmena-passwordless-reboot/) and [NixOS server hosting with Garnix](https://garnix.io/blog/hosting-nixos).

Additional references: [Colmena project and documentation](https://github.com/zhaofengli/colmena), [Colmena unstable manual](https://colmena.cli.rs/unstable/).
