---
title: Builder Factory and Restricted Store SSH
---

# Builder Factory and Restricted Store SSH

Offloading heavy builds (`aarch64-linux` cross/native builds, Rust/C++ LTO targets, or NixOS VM tests) from laptops and lightweight CI runners to dedicated remote builders requires giving clients SSH access to the builder's Nix daemon. If you grant that access using a normal shell account in `nix.settings.trusted-users`, any compromised CI runner or laptop gains interactive shell execution, SSH port forwarding, and root-equivalent control over the builder.

A **Builder Factory** solves this by provisioning standardized, stateless NixOS builder nodes whose SSH ingress is locked down exclusively to the Nix store protocol via `ForceCommand` and OpenSSH `restrict` directives.

## Restricted Store SSH (`ssh://` vs. `ssh-ng://`)

Nix supports two SSH store protocols, and your `ForceCommand` wrapper must match the protocol your clients use:

| Protocol | Remote Command Invoked by Nix | Capabilities |
| :--- | :--- | :--- |
| `ssh://` (legacy) | `nix-store --serve --write` | Basic store path upload/build; single-threaded framing |
| `ssh-ng://` (modern) | `nix-daemon --stdio` | Full binary-cache/daemon protocol, multiplexed logs, modern flakes |

In 2025–2026 deployments, `ssh-ng://` is the standard choice for remote builders because it supports full `nix-daemon` protocol features and clean error reporting. However, `nix-daemon --stdio` requires the connecting user to have permission to talk to the local daemon (and for remote builds that pass `builders` or custom store options, `trusted-users` or `allowed-users` must be configured deliberately).

> [!WARNING]
> Even with `ForceCommand` restricting SSH to `nix-daemon --stdio`, adding the `nix-builder` account to `nix.settings.trusted-users` allows a connected client to pass `--option sandbox false` or `--option post-build-hook ...` inside the Nix protocol unless you restrict those options or trust the client fleet. For **multi-tenant or untrusted CI runners**, keep `nix-builder` in `allowed-users` (not `trusted-users`) and require signed inputs or isolated per-tenant builder VMs.

## Configuring a Builder Node with Restricted SSH

The following NixOS module (`roles/builder-factory.nix`) turns any host into a hardened remote builder. It creates a dedicated `nix-builder` user, disables interactive shells and SSH forwarding, and enforces a `ForceCommand` wrapper that accepts only `nix-daemon --stdio` (and optionally `nix-store --serve --write` for legacy clients):

```nix
# roles/builder-factory.nix
{ pkgs, lib, config, ... }:

let
  restrictedNixSsh = pkgs.writeShellScript "restricted-nix-ssh" ''
    set -euo pipefail

    case "''${SSH_ORIGINAL_COMMAND:-}" in
      "nix-daemon --stdio")
        exec ${config.nix.package}/bin/nix-daemon --stdio
        ;;
      "nix-store --serve --write")
        exec ${config.nix.package}/bin/nix-store --serve --write
        ;;
      *)
        echo "Error: command not permitted on builder host" >&2
        exit 1
        ;;
    esac
  '';
in
{
  users.groups.nix-builder = {};
  users.users.nix-builder = {
    isSystemUser = true;
    group = "nix-builder";
    shell = pkgs.bashInteractive;
    openssh.authorizedKeys.keys = [
      # Replace with your CI runner / workstation public keys
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI... ci-runner-01"
    ];
  };

  services.openssh.extraConfig = ''
    Match User nix-builder
      AllowAgentForwarding no
      AllowTcpForwarding no
      PermitTTY no
      X11Forwarding no
      PermitUserEnvironment no
      ForceCommand ${restrictedNixSsh}
  '';

  nix = {
    settings = {
      sandbox = true;
      # Use allowed-users for untrusted clients; trusted-users only for trusted internal CI
      allowed-users = [ "nix-builder" ];
      trusted-users = [ "root" "@wheel" "nix-builder" ];
      max-jobs = "auto";
      cores = 0; # Use all available cores per build
      auto-optimise-store = true;
      min-free = 20 * 1024 * 1024 * 1024; # Trigger GC below 20 GiB free
      max-free = 60 * 1024 * 1024 * 1024; # Free up to 60 GiB
    };

    gc = {
      automatic = true;
      dates = "hourly";
      options = "--delete-older-than 3d";
    };
  };
}
```

### Protecting Builder Stability Under Heavy Load

Large parallel C++ or Rust LTO links can exhaust host RAM and trigger the kernel OOM killer, taking down `sshd` or `nix-daemon` itself. Add systemd resource controls to `nix-daemon.service` on every builder node:

```nix
systemd.services.nix-daemon.serviceConfig = {
  MemoryHigh = "85%";
  MemoryMax = "92%";
  OOMPolicy = "kill";
};
```

## Configuring Clients (`nix.buildMachines`)

On client hosts (CI runners, workstations, or Hydra coordinators), configure `nix.distributedBuilds = true` and register the builder fleet declaratively. Because `nix-daemon` runs as `root` on the client, SSH reads `/root/.ssh/known_hosts` (or `/etc/ssh/ssh_known_hosts` via `programs.ssh.knownHosts`) and the specified `sshKey` (deployed via `sops-nix` or `agenix`, readable only by `root`):

```nix
# modules/remote-builders.nix
{ ... }:

{
  nix = {
    distributedBuilds = true;
    extraOptions = ''
      builders-use-substitutes = true
    '';
    buildMachines = [
      {
        hostName = "build01.internal";
        sshUser = "nix-builder";
        sshKey = "/run/secrets/nix-builder-ssh-key";
        protocol = "ssh-ng";
        systems = [ "x86_64-linux" "aarch64-linux" ];
        maxJobs = 16;
        speedFactor = 4;
        supportedFeatures = [ "nixos-test" "benchmark" "big-parallel" "kvm" ];
      }
    ];
  };

  programs.ssh.knownHosts."build01.internal".publicKey =
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI... build01-host-key";
}
```

Setting `builders-use-substitutes = true` is critical: it lets the builder fetch pre-built dependencies directly from `cache.nixos.org` or your internal Harmonia cache instead of forcing the client to upload hundreds of megabytes of build inputs over SSH.

### Verifying End-to-End Connectivity

Test the restricted SSH connection and remote build pipeline directly from the client:

```bash
# 1. Verify interactive shell is rejected by ForceCommand
sudo ssh -i /run/secrets/nix-builder-ssh-key nix-builder@build01.internal id
# Expected: "Error: command not permitted on builder host" (exit 1)

# 2. Verify Nix store ping succeeds over ssh-ng://
sudo nix store ping --store "ssh-ng://nix-builder@build01.internal?ssh-key=/run/secrets/nix-builder-ssh-key"

# 3. Force a local derivation to build remotely (0 local jobs)
nix build --max-jobs 0 nixpkgs#hello
```

## Scaling the Builder Factory with Post-Build Hooks

When multiple CI runners share a builder fleet, every build artifact produced on `build01` should immediately be signed and pushed to your central binary cache (Harmonia or S3/Attic) so subsequent runners get instant cache hits rather than re-triggering builds. Attach a `post-build-hook` script in `roles/builder-factory.nix` that uploads `$OUT_PATHS` asynchronously or via a local upload queue so slow cache uploads do not block builder slots.

## Failure Modes and Security Pitfalls

### Protocol Mismatch (`ssh://` vs. `ssh-ng://`)

If a client uses `ssh://` (`nix-store --serve`) while the server's `ForceCommand` only permits `nix-daemon --stdio` (or vice versa), remote builds fail immediately with `error: cannot start nix-daemon` or `unexpected EOF reading a line`. Always test both `nix store ping` and a `--max-jobs 0` build after changing `protocol` or `ForceCommand`.

### Missing Host Keys in `/etc/ssh/ssh_known_hosts`

Because `nix-daemon` runs non-interactively as `root`, OpenSSH cannot prompt `Are you sure you want to continue connecting?`. If `programs.ssh.knownHosts` is missing the builder's host key, remote builds silently fall back to local execution or fail with `Host key verification failed`. Automate populating `knownHosts` from your centralized `lib/inventory.nix` whenever a new builder is provisioned.

### Disk Exhaustion on Ephemeral Builders

Builders accumulate intermediate outputs rapidly. Without `min-free` / `max-free` thresholds *and* an hourly `nix.gc` timer, a single large kernel or Chromium build can fill `/nix/store` to 100%, causing all subsequent builds—and even `sshd` state—to fail with `ENOSPC`.
