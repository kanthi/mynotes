---
title: NixOS containers
---

# NixOS containers

NixOS containers (`containers.<name>`) run full NixOS systems inside lightweight `systemd-nspawn` namespaces on a NixOS host. Unlike OCI/Docker containers that ship separate Linux distributions and package managers inside tarballs, a NixOS container evaluates a standard NixOS module set, shares the host's `/nix/store` read-only, and boots its own `systemd` PID 1. This makes `containers.<name>` ideal for isolating multi-service workloads, testing multi-host network topologies on one machine, or running services with conflicting system-level settings without hypervisor overhead.

## `systemd-nspawn` vs. OCI containers vs. microVMs

| Dimension | NixOS Containers (`systemd-nspawn`) | OCI Containers (Podman/Docker) | MicroVMs (KVM / Cloud Hypervisor) |
| :--- | :--- | :--- | :--- |
| **Kernel** | Shared with host | Shared with host | Isolated guest kernel |
| **Init system** | Full `systemd` inside container | Single entrypoint binary | Full `systemd` inside guest |
| **Store sharing** | Host `/nix/store` mounted read-only | Self-contained image layers | Virtiofs or disk image |
| **Best use case** | Multi-unit NixOS service isolation | Upstream OCI images and apps | Untrusted workloads / kernel isolation |

## Declarative container configuration

Every `containers.<name>` entry defines an independent NixOS evaluation. To avoid evaluating `nixpkgs` twice per container (which slows down `nixos-rebuild`), pass `nixpkgs.pkgs = pkgs;` inside the container's `config` block or share `specialArgs`.

```nix
{ config, pkgs, ... }:
{
  # Enable NAT so private-network containers can reach the internet
  networking.nat = {
    enable = true;
    internalInterfaces = [ "ve-+" ];
    externalInterface = "eth0";
  };

  # Allow container-to-host and inter-container traffic on veth interfaces
  networking.firewall.trustedInterfaces = [ "ve-+" ];

  containers.forge = {
    autoStart = true;

    # Stateless rootfs on tmpfs; only bind-mounted directories persist across restarts
    ephemeral = true;

    privateNetwork = true;
    hostAddress = "10.233.1.1";
    localAddress = "10.233.1.2";

    # Expose host-decrypted secrets and persistent state safely
    bindMounts = {
      "/var/lib/forgejo" = {
        hostPath = "/srv/containers/forge/data";
        isReadOnly = false;
      };
      "/run/secrets/forge-env" = {
        hostPath = config.sops.secrets."forge/env".path;
        isReadOnly = true;
      };
    };

    config = { config, pkgs, lib, ... }: {
      # Reuse the host's evaluated pkgs set
      nixpkgs.pkgs = pkgs;

      system.stateVersion = "25.05";

      networking = {
        firewall = {
          enable = true;
          allowedTCPPorts = [ 3000 ];
        };
        # Use host's resolved or explicit DNS inside the isolated netns
        nameservers = [ "9.9.9.9" "1.1.1.1" ];
      };

      services.forgejo = {
        enable = true;
        settings.server.HTTP_PORT = 3000;
      };
    };
  };
}
```

> [!CAUTION]
> Keep container names at **11 characters or fewer**. Linux interface names are capped at 15 bytes (`IFNAMSIZ`), and `systemd-nspawn` prefixes host-side veth interfaces with `vb-` or `ve-` (3 characters plus a null terminator). A 12+ character container name causes `container@<name>.service` to fail during network namespace setup.

## Persistent vs. ephemeral root filesystems

- **`ephemeral = false` (default)**: `systemd-nspawn` creates a persistent root directory at `/var/lib/nixos-containers/<name>`. State written anywhere inside the container survives restarts, which can accumulate drift over time.
- **`ephemeral = true`**: The container boots with a clean `tmpfs` (or overlay) root on every start. Only explicit `bindMounts` persist. This enforces immutability for containers just like an erase-your-darlings host.

## Managing containers imperatively and declaratively

NixOS registers each declarative container as `container@<name>.service` under systemd. You can inspect and enter running containers using `nixos-container` or `machinectl`:

```bash
# List all containers and their state
sudo nixos-container list
machinectl list

# Check systemd status inside the container
sudo nixos-container status forge
sudo nixos-container run forge -- systemctl status forgejo.service

# Open an interactive root shell inside the container namespace
sudo nixos-container root-login forge

# Inspect host-side veth interfaces and NAT rules
ip addr show type veth
sudo nft list ruleset | grep -A 10 "ve-+"
```

> [!NOTE]
> Avoid mixing imperative `nixos-container create` with declarative `containers.<name>` for the same name. Declarative containers are rebuilt and switched atomically as part of `nixos-rebuild switch`, whereas imperative containers live outside your flake and must be updated manually with `nixos-container update`.

## Passing secrets without leaking to `/nix/store`

Because `containers.<name>.config` is evaluated by Nix, any literal secret string placed inside it lands in the host's `/nix/store` with world-readable permissions. Instead:
1. Decrypt the secret on the host with `sops-nix` or `agenix` into `/run/secrets/...`.
2. Mount that specific secret file into the container with `bindMounts` (`isReadOnly = true`).
3. Point the container service's `EnvironmentFile` or credential path at the bind-mounted location.

## Failure-mode analysis

1. **Veth interface name truncation (>11 chars)**: Naming a container `analytics-db` (12 chars) causes `systemd-nspawn` to fail creating `ve-analytics-db` (15 chars + null). Always use short names (`adb`, `forge`, `proxy`) and set descriptive hostnames inside `config.networking.hostName` if needed.
2. **No outbound network from `privateNetwork` containers**: Enabling `privateNetwork = true` isolates the container in its own network namespace with no default route unless `hostAddress`/`localAddress` are set AND `networking.nat.enable = true` (with `internalInterfaces = [ "ve-+" ]`) is configured on the host.
3. **DNS resolution failures inside the container**: `systemd-nspawn` binds `/etc/resolv.conf` differently depending on whether `systemd-resolved` runs on the host. Explicitly setting `networking.nameservers` (or enabling `services.resolved` inside the container) prevents silent DNS timeouts when `privateNetwork = true`.
4. **Data loss with `ephemeral = true`**: Enabling `ephemeral = true` on a container running PostgreSQL or SQLite without bind-mounting `/var/lib/postgresql` wipes the database on every `systemctl restart container@<name>`.

For running standard OCI images instead of full NixOS OS containers, see [Podman and Docker patterns](09-podman-docker.md). For host firewall and NAT rules, see [firewall discipline](05-firewall-discipline.md), and for secret decryption on the host, see [sops-nix](02-sops-nix.md).

## LXD and virtual machines

LXD on NixOS can provide a managed layer for system containers and virtual machines, while libvirt or a dedicated microVM tool may fit other requirements better. Select the isolation boundary first: containers share the host kernel; a VM gives the guest its own kernel. Declaratively enable the service and network/storage prerequisites, then verify host permissions and bridge connectivity instead of assuming that the guest can reach the network. The older flake-based LXD example is useful as a pattern, but verify current module names and LXD behavior before copying it: [NixOS with LXD](https://www.adaltas.com/en/2022/05/13/nixos-flakes-lxd-vm/).
