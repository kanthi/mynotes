---
title: nixos-anywhere, comin, and the NixOS Deployment Landscape
---

# nixos-anywhere, comin, and the NixOS Deployment Landscape

Provisioning a blank machine and converging an existing fleet solve different operational problems. Bootstrapping bare metal or a fresh cloud instance requires partitioning disks, formatting filesystems, installing an initial closure, and planting host identity keys. Day-2 fleet management requires evaluating updates, distributing closures, switching generations safely, and rolling back when a service fails to start.

![NixOS provisioning and deployment lifecycle from bare-metal bootstrap via nixos-anywhere through push-based fleet orchestration and pull-based GitOps with comin](../../images/diagram-nix-deploy-landscape.svg)

## Bootstrapping with nixos-anywhere

`nixos-anywhere` turns any Linux host reachable over SSH with root access into a freshly partitioned NixOS machine in a single command. It eliminates manual ISO mounting, interactive `fdisk` sessions, and two-stage bootstrap scripts.

Under the hood, `nixos-anywhere` executes four sequential phases:

1. **Kexec phase**: If the target is running Debian, Ubuntu, Fedora, or a provider rescue image rather than a NixOS installer, `nixos-anywhere` copies a minimal NixOS installer kernel and initrd to the target and executes `kexec` to pivot into a clean RAM-backed NixOS environment.
2. **Disko phase**: It uploads and runs the host's declarative [disko](01-disko.md) script, wiping target block devices, creating GPT/MBR partitions, setting up LUKS/ZFS/Btrfs/ext4, and mounting everything under `/mnt`.
3. **Install phase**: It copies the target `system.build.toplevel` closure (either built locally and streamed over SSH, or built on the remote host) and runs `nixos-install`, injecting any extra bootstrap files such as SSH host keys or decryption identities.
4. **Reboot phase**: It unmounts `/mnt` and reboots the host into the newly installed NixOS generation.

### Production Flake and Invocation

A host provisioned by `nixos-anywhere` needs both a `disko` configuration and a `nixosConfiguration` in the same flake:

```nix
# flake.nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, disko, ... }: {
    nixosConfigurations.edge-01 = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        disko.nixosModules.disko
        ./hosts/edge-01/configuration.nix
        ./hosts/edge-01/disk-config.nix
      ];
    };
  };
}
```

When bootstrapping, avoid committing private SSH host keys or `age` identity keys to Git. Instead, stage them in a temporary directory with strict permissions and pass `--extra-files` so `nixos-anywhere` places them into `/mnt` before the first boot:

```bash
#!/usr/bin/env bash
set -euo pipefail

TMP_EXTRA="$(mktemp -d)"
trap 'rm -rf "$TMP_EXTRA"' EXIT

install -d -m 0755 "$TMP_EXTRA/etc/ssh"
# Fetch host private key from your password manager or KMS into the staging dir
umask 077
op read "op://Infra/edge-01-ssh/private_key" > "$TMP_EXTRA/etc/ssh/ssh_host_ed25519_key"
chmod 0600 "$TMP_EXTRA/etc/ssh/ssh_host_ed25519_key"

nix run github:nix-community/nixos-anywhere -- \
  --flake .#edge-01 \
  --extra-files "$TMP_EXTRA" \
  --generate-hardware-config nixos-generate-config ./hosts/edge-01/hardware-configuration.nix \
  --target-host root@203.0.113.42
```

> [!IMPORTANT]
> If you omit `--generate-hardware-config`, ensure your host module explicitly declares the storage and network kernel modules (`boot.initrd.availableKernelModules`) required for the target hardware, or the machine will drop to an emergency shell on first boot.

### Remote Builds and Cross-Architecture Bootstrap

By default, `nixos-anywhere` evaluates and builds the closure on the operator's workstation and copies it over SSH. When provisioning an `aarch64-linux` server from an `x86_64-linux` laptop without `binfmt` emulation—or when the operator is on a slow uplink—pass `--build-on remote` (or `--build-on auto`) so the target's RAM-backed installer builds or substitutes from your binary cache directly.

```bash
nix run github:nix-community/nixos-anywhere -- \
  --flake .#arm-node-01 \
  --build-on remote \
  --target-host root@198.51.100.14
```

## Pull-Based GitOps with comin

Push-based tools (`deploy-rs`, `colmena`, `nixos-rebuild --target-host`) require inbound SSH reachability from an operator laptop or CI runner to every managed host. That assumption breaks down for edge nodes behind CGNAT, roaming developer workstations, or locked-down appliances where inbound SSH is prohibited.

`comin` reverses the control plane. It runs as a systemd service (`comin.service`) on each NixOS host, polls one or more Git remotes on a schedule, evaluates or fetches the host's `nixosConfigurations.<hostname>` output, and runs `switch-to-configuration` locally.

### Configuring comin

Add the `comin` NixOS module to your fleet flake and declare the repository remotes and branch tracking rules:

```nix
# modules/nixos/comin.nix
{ inputs, config, ... }:
{
  imports = [ inputs.comin.nixosModules.comin ];

  services.comin = {
    enable = true;
    hostname = config.networking.hostName;

    remotes = [
      {
        name = "origin";
        url = "https://git.example.com/infra/nixos-fleet.git";
        branches = {
          main = {
            name = "main";
            operation = "switch";
          };
          testing = {
            name = "testing";
            operation = "test";
          };
        };
        poller.period = 60;
      }
    ];

    # Expose Prometheus metrics on localhost for scraping
    exporter = {
      listenAddress = "127.0.0.1";
      port = 9182;
    };
  };
}
```

Two operational features make `comin` practical in production:

- **Two-branch promotion (`testing` vs. `main`)**: Pushing a commit to `testing` triggers `nixos-rebuild test` semantics (activates the configuration without writing a bootloader entry). If the commit breaks networking or the service, a reboot automatically restores the previous generation. Merging to `main` writes the permanent boot entry (`switch`).
- **Commit signature verification**: `comin` supports verifying GPG/SSH signatures on fetched commits against a list of trusted operator public keys before evaluating untrusted Nix expressions on the host.

> [!WARNING]
> Evaluating a large NixOS flake locally on a 1 GB RAM VPS can trigger the Linux OOM killer. In resource-constrained fleets, build host closures in CI, push them to a binary cache (such as Harmonia or Attic), and enable binary substitution on the targets so `comin` downloads pre-built store paths rather than compiling packages locally.

## Comparing the 2025–2026 Deployment Landscape

Each deployment tool occupies a distinct niche defined by its transport model, rollback guarantee, and scale ceiling:

| Tool | Model | Transport | Rollback Mechanism | Best Fit |
| :--- | :--- | :--- | :--- | :--- |
| `nixos-rebuild --target-host` | Push | SSH | Manual `--rollback` | Small fleets (1–5 hosts), quick one-off fixes |
| `deploy-rs` | Push | SSH | Automatic magic rollback | Critical hosts where a bad network change must self-revert; see [deploy-rs](03-deploy-rs.md) |
| `colmena` | Push | SSH (parallel) | Manual generation switch | Medium-to-large fleets (10–200 hosts) with tag-based rollouts; see [colmena](04-colmena.md) |
| `nixson` | Push + Web UI | SSH / WireGuard | Git revert + redeploy | Teams wanting an Ansible-style JSON inventory, web forms, vault, and `nixos-anywhere` console; see [Nixson](19-nixson-json-inventory-and-web-ui.md) |
| `nixos-anywhere` | Bootstrap | SSH + kexec | Re-run / rescue | Day-0 bare-metal and VPS provisioning from scratch |
| `comin` | Pull (GitOps) | Outbound HTTPS/Git | Git revert or `testing` reboot | NATed edge nodes, workstations, and CI-driven GitOps fleets |
| `systemd-sysupdate` | Pull (A/B image) | HTTPS | Automatic boot-counting | Immutable appliance fleets with signed UKI/disk images |

> [!TIP]
> Most production NixOS teams combine two tools rather than forcing one to do everything: `nixos-anywhere` handles Day-0 provisioning, and either `colmena` (for push-based data-center fleets) or `comin` (for pull-based edge/workstation fleets) handles Day-2 convergence.

## Failure Modes and Recovery

### Kexec Fails on Cloud VMs or Secure Boot Hosts

Some cloud hypervisors and UEFI Secure Boot configurations reject `kexec_file_load` with `Operation not permitted`. When `kexec` fails, `nixos-anywhere` cannot pivot into the NixOS installer from the vendor OS.

**Mitigation**: Boot the machine into the provider's rescue ISO or netboot a NixOS installer image directly, then run `nixos-anywhere --phases disko,install,reboot` to skip the `kexec` phase entirely.

### Incorrect Permissions on `--extra-files`

If an SSH host private key injected via `--extra-files` has `0644` permissions (for example, checked out from Git or copied without `umask 077`), OpenSSH refuses to load the host key on boot, locking out remote access.

**Mitigation**: Always stage `--extra-files` in a temporary script that explicitly runs `chmod 0600` on private keys and `chmod 0700` on sensitive directories before invoking `nixos-anywhere`.

### Unverified Git Remotes in comin

Because `comin` runs as `root` and evaluates `flake.nix` from a Git repository, anyone who gains write access to the tracked branch gains root code execution across the entire fleet.

**Mitigation**: Enforce signed commits on `main` and `testing`, configure `comin` to verify commit signatures against a pinned keyring, and lock repository branch protection rules so only reviewed pull requests reach the tracked branches.
