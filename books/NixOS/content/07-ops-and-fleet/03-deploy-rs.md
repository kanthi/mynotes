---
title: deploy-rs
---

# deploy-rs

Running `nixos-rebuild switch --target-host` over SSH has two production hazards: it only manages the `system` profile, and if the new configuration breaks `sshd`, `nftables`, or routing, the host is stranded until someone attaches a serial console or IPMI.

`deploy-rs` solves both problems with a stateless Rust CLI that builds closures, copies them over SSH (`nix copy`), activates arbitrary Nix profiles on the target, and enforces a two-phase handshake (**magicRollback**) that automatically reverts the host if your SSH connection does not survive activation.

![deploy-rs push deployment flow from local flake evaluation and closure copy over SSH to remote profile activation and magicRollback confirmation](../../images/nix-deploy-flow.svg)

## Flake configuration

Add `deploy-rs` to your `flake.nix` inputs, define a `deploy` output attribute set, and wire `deployChecks` into `checks` so `nix flake check` validates your deployment schema before you ever push:

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    deploy-rs = {
      url = "github:serokell/deploy-rs";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, deploy-rs, ... }:
    let
      system = "x86_64-linux";
    in
    {
      nixosConfigurations.edge-01 = nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [ ./hosts/edge-01/configuration.nix ];
      };

      deploy.nodes.edge-01 = {
        hostname = "edge-01.internal.example.net";
        sshUser = "deploy";
        user = "root";
        fastConnection = false;
        remoteBuild = false;
        magicRollback = true;
        autoRollback = true;
        confirmTimeout = 30;

        profiles.system = {
          path = deploy-rs.lib.${system}.activate.nixos self.nixosConfigurations.edge-01;
        };
      };

      checks = builtins.mapAttrs
        (sys: deployLib: deployLib.deployChecks self.deploy)
        deploy-rs.lib;
    };
}
```

> [!NOTE]
> `deployChecks` runs schema validation and verifies that every `path` in `self.deploy.nodes` evaluates to a valid activation derivation. If you cross-deploy from an `aarch64-darwin` laptop to `x86_64-linux` servers, ensure `deploy-rs.lib.x86_64-linux.activate.nixos` is used for the target profile while your local `nix flake check` only evaluates checks for your host system (or runs on a Linux CI runner).

## How `magicRollback` prevents lockouts

Unlike `nixos-rebuild`, `deploy-rs` splits activation into an optimistic switch followed by an explicit confirmation:

1. **Pre-flight:** `deploy` builds the target profile closure locally (or remotely with `remoteBuild = true`) and pushes it to the target store via `nix copy`.
2. **Forked watchdog:** On the target host, the `deploy-rs` activator creates a temporary lock/canary file and forks a background watchdog timer (`confirmTimeout`, default `30` seconds).
3. **Activation:** The activator switches `/nix/var/nix/profiles/system` and runs `switch-to-configuration switch`.
4. **Confirmation:** Once activation finishes, the local `deploy` process opens a fresh SSH command to delete the canary file on the target.
5. **Automatic rollback:** If the new firewall rule, `systemd-networkd` config, or `sshd` change severed connectivity, the confirmation command never arrives. When `confirmTimeout` expires, the remote watchdog restores the previous profile symlink and re-runs `switch-to-configuration switch` on the old generation.

> [!IMPORTANT]
> If `deploy` connects over a VPN (WireGuard or Tailscale) that restarts during `switch-to-configuration`, re-establishing the tunnel can take 15-45 seconds. Increase `confirmTimeout = 60;` (or `90`) on VPN-managed hosts so `magicRollback` does not trigger a false-positive rollback while the tunnel is negotiating.

## Day-to-day CLI workflow

Run `deploy` directly from the flake or install it in your `devShell`:

```bash
# Deploy all profiles on all nodes (runs flake checks first)
nix run github:serokell/deploy-rs -- .

# Deploy a single node
nix run github:serokell/deploy-rs -- .#edge-01

# Deploy a single profile on a node
nix run github:serokell/deploy-rs -- .#edge-01.system

# Skip `nix flake check` during rapid iteration
nix run github:serokell/deploy-rs -- --skip-checks .#edge-01

# Build on the remote target instead of the local workstation (useful from macOS)
nix run github:serokell/deploy-rs -- --remote-build .#edge-01

# Dry-activate: print what systemd units would restart without switching
nix run github:serokell/deploy-rs -- --dry-activate .#edge-01
```

## Privilege separation (`sshUser` vs `user`)

Never SSH directly as `root` in production. Set `sshUser = "deploy"` and `user = "root"`, then grant the `deploy` user passwordless `sudo` (or restrict it to Nix activation commands) and add it to `nix.settings.trusted-users`:

```nix
{
  users.users.deploy = {
    isNormalUser = true;
    openssh.authorizedKeys.keys = [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI... ops@workstation"
    ];
  };

  security.sudo.extraRules = [{
    users = [ "deploy" ];
    commands = [{
      command = "ALL";
      options = [ "NOPASSWD" ];
    }];
  }];

  nix.settings.trusted-users = [ "root" "deploy" ];
}
```

## Failure modes and guardrails

| Failure Mode | Root Cause | Prevention |
| :--- | :--- | :--- |
| Deployment hangs indefinitely at activation | `sshUser` requires a `sudo` password without `--interactive-sudo` | Configure `NOPASSWD` for `deploy` (or pass `--interactive-sudo` for one-off manual runs). |
| `nix copy` rejected by remote daemon | `sshUser` is not listed in `nix.settings.trusted-users` | Add `"deploy"` to `nix.settings.trusted-users` on the target host. |
| False rollback during `switch-to-configuration` | WireGuard/Tailscale/systemd-networkd restart takes longer than 30s | Increase `confirmTimeout = 60;` and `activationTimeout = 300;` on slow or VPN-routed nodes. |
| Cross-architecture build fails on macOS | Building `x86_64-linux` derivations locally without a Linux builder | Pass `--remote-build` (or configure a [Nix remote builder](../03-nixos-host/02-flake-host.md)). |
| `magicRollback` cannot undo non-declarative state | Database schema migration or external API side effect already ran | Keep migrations backward-compatible across N and N-1 releases; never rely on Nix rollback to revert DB schemas. |

## Remote deployment workflow and rollback

A remote NixOS rollout should begin with a configuration built from a reviewed flake revision, then transfer the closure to the target and activate it using a tool such as deploy-rs. Keep SSH identity and target access explicit, and ensure the system's bootloader retains a known-good generation before changing a remote host. A successful activation command is not a health check: verify critical units and network access from an independent session, and preserve a recovery route before changing SSH, firewall, or storage configuration. For a small host, a manually built and copied closure may be easier to reason about than adding a deployment framework; fleet size and rollback needs determine the tradeoff. Reference: [deploying a flake-hosted NixOS configuration](https://crystalwobsite.gay/posts/2025-02-09-deploying_nixos).

## Remote deployment with `nixos-rebuild`

For a small fleet, `nixos-rebuild` can build a configuration locally or on a designated builder and activate it on a remote host over SSH. This keeps the deployment interface close to the standard NixOS generation workflow, while tools such as Colmena add fleet inventory and parallel rollout features. Verify that the target architecture and flake output match the host, use a restricted deployment identity, and retain an accessible previous generation before switching remotely. Keep SSH, firewall, bootloader, and network changes behind a canary or recovery console. Reference: [remote NixOS deployment with nixos-rebuild](https://www.haskellforall.com/2023/01/announcing-nixos-rebuild-new-deployment.html).
