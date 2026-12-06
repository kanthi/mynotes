# deploy-rs: field notes for my fleet

`deploy-rs` is a flake-native NixOS and profile deployment tool designed around one core safety mechanism: **magic rollback**. Unlike `nixos-rebuild --target-host`, which activates a new configuration and exits immediately, `deploy-rs` spawns a watchdog on the target host that automatically reverts to the previous generation if the deployment client loses connectivity or fails to confirm health within a configurable timeout.

## How magic rollback works

During a deployment, `deploy-rs` executes a three-phase handshake:

1. **Copy**: `nix copy` transfers the evaluated store paths to the target host over SSH.
2. **Activate with watchdog**: `deploy-rs` launches an activation script on the target that switches the profile (`switch-to-configuration switch`) and simultaneously starts a background timer (`confirmTimeout`, default 30 seconds).
3. **Confirm**: Once activation succeeds, the local `deploy-rs` process opens a new SSH connection to remove the confirmation lock file. If the target host dropped off the network (bad firewall rule, broken WireGuard config, crashed `sshd`), the confirmation never arrives and the target automatically activates the previous profile generation.

> [!TIP]
> Magic rollback only protects against network lockouts and immediate service failures during activation. It does not roll back across a reboot if the new kernel fails to boot—pair `deploy-rs` with bootloader fallback or IPMI/serial access for kernel changes.

## Production flake layout

A clean `deploy-rs` configuration separates `nixosConfigurations` from `deploy.nodes` and wires `deployChecks` into `nix flake check` so CI catches broken profile types before any host is touched.

```nix
# flake.nix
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

      nixosConfigurations.db-01 = nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [ ./hosts/db-01/configuration.nix ];
      };

      deploy.nodes = {
        edge-01 = {
          hostname = "203.0.113.10";
          fastConnection = false;
          remoteBuild = false;
          sshUser = "deploy";
          user = "root";
          activationTimeout = 240;
          confirmTimeout = 30;
          profiles.system = {
            path = deploy-rs.lib.${system}.activate.nixos self.nixosConfigurations.edge-01;
          };
        };

        db-01 = {
          hostname = "10.10.0.20";
          sshUser = "deploy";
          user = "root";
          # Disable automatic rollback only if deliberately changing the management VPN/IP
          autoRollback = true;
          magicRollback = true;
          profiles.system = {
            path = deploy-rs.lib.${system}.activate.nixos self.nixosConfigurations.db-01;
          };
        };
      };

      # Validate deploy-rs schema and profile paths in CI
      checks.${system} = deploy-rs.lib.${system}.deployChecks self.deploy;
    };
}
```

For multi-host orchestration alternatives and comparison with Colmena, see [Fleet Deployments with Colmena](../13-platform-engineering/09-fleet-deployments-colmena.md) and [Lab H2: Git-SHA Edge VM and Magic Rollback](../14-production-labs/07-lab-h2-git-sha-edge-vm-and-magic-rollback.md).

## Target host permissions for non-root SSH

Running deployments as a dedicated `deploy` user rather than `root` requires two things on the target host:

1. `deploy` must be in `nix.settings.trusted-users` so `nix copy` can upload store paths (or use a signed binary cache).
2. `deploy` needs passwordless `sudo` for activation, or `sudo` restricted to Nix profile activation commands.

```nix
# modules/deploy-target.nix
{ ... }:
{
  users.users.deploy = {
    isNormalUser = true;
    extraGroups = [ "wheel" ];
    openssh.authorizedKeys.keys = [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleDeployKey ci-runner"
    ];
  };

  nix.settings.trusted-users = [ "root" "deploy" ];

  # Allow wheel users (or specifically 'deploy') to activate without interactive password prompts
  security.sudo.extraRules = [
    {
      users = [ "deploy" ];
      commands = [
        {
          command = "/nix/store/*/bin/activate-rs";
          options = [ "NOPASSWD" ];
        }
        {
          command = "/nix/var/nix/profiles/system/bin/switch-to-configuration";
          options = [ "NOPASSWD" ];
        }
      ];
    }
  ];
}
```

## Daily fleet commands

```bash
# Deploy to a single node
nix run github:serokell/deploy-rs -- .#edge-01

# Deploy to all nodes in the flake
nix run github:serokell/deploy-rs -- .

# Preview activation without committing (useful before firewall or network edits)
nix run github:serokell/deploy-rs -- .#edge-01 --dry-activate

# Skip flake checks when deploying a hotfix (use sparingly)
nix run github:serokell/deploy-rs -- .#edge-01 --skip-checks
```

## Failure modes in fleet operations

### Magic rollback fires on legitimate slow activations

If `switch-to-configuration` restarts a heavy service or `sshd` takes longer than `confirmTimeout` (30s) to accept new connections, the confirmation check times out and reverts a healthy deployment.

**Mitigation:** Increase `confirmTimeout = 60;` and `activationTimeout = 600;` for hosts running large databases or slow systemd unit restarts.

### `nix copy` fails with signature verification errors

When `sshUser` is not listed in `nix.settings.trusted-users`, the remote `nix-daemon` rejects unsigned or locally built store paths during `nix copy` with `cannot add path ... because it lacks a valid signature`.

**Mitigation:** Add the `deploy` user to `nix.settings.trusted-users`, or sign your builds with a store secret key (`nix store sign`) whose public key is listed in `nix.settings.trusted-public-keys` on the target host.

### `deployChecks` fails on heterogeneous architectures

Running `nix flake check` on an `x86_64-linux` laptop evaluates `deployChecks` for every architecture in `checks`. If `deploy.nodes` contains `aarch64-linux` hosts and `deployChecks` is evaluated under `x86_64-linux` without `binfmt` or a matching builder, CI fails.

**Mitigation:** Pass `--system` explicitly when calling `deploy-rs.lib.${nodeSystem}.activate.nixos` for each node, and gate architecture-specific checks per system output in `checks.${system}`.

### Deliberate IP or SSH port changes trigger rollback

Changing the host's management IP, WireGuard endpoint, or `services.openssh.ports` in a single deployment breaks the confirmation connection from the old address, causing `deploy-rs` to revert the change.

**Mitigation:** Perform management-plane transitions in two steps (add the new IP/port alongside the old one, deploy, switch client target, then remove the old IP/port), or explicitly pass `--magic-rollback false --auto-rollback false` after testing the configuration in a VM.
