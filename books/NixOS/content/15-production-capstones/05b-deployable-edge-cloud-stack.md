---
title: 'Deployable Edge Cloud ("Verlegefähige Cloud"): Talos, Proxmox, and NixOS'
---

# Deployable Edge Cloud ("Verlegefähige Cloud"): Talos, Proxmox, and NixOS

A deployable edge cloud (*Verlegefähige Cloud*) is a self-contained compute rack or ruggedized transit case designed to operate in Disconnected, Intermittent, or Limited-bandwidth (DIL) environments. Combining **Proxmox VE** for bare-metal virtualization, **Talos Linux** for immutable API-driven Kubernetes nodes, and **NixOS** as the declarative management and air-gap distribution plane eliminates manual drift when hardware is shipped, powered on in the field, and isolated from upstream registries.

## Three-Layer Architecture and Role Separation

Each layer owns a strict boundary so that no single component becomes a snowflake:

| Layer | Platform | Responsibility | Persistence |
|---|---|---|---|
| Hypervisor | Proxmox VE | Bare-metal KVM, ZFS/Ceph local storage, VLAN bridges (`vmbr0`, `vmbr1`) | ZFS pool, VM images |
| Workload Cluster | Talos Linux (K8s) | Immutable container runtime, Cilium CNI, declarative `machineconfig` | Ephemeral root, Ceph/Longhorn PVCs |
| Control & Supply Plane | NixOS (`ops-edge`) | PXE/iPXE boot server, `harmonia` Nix cache, `zot` OCI mirror, WireGuard uplink, `sops-nix` | `/persist` (bundles, keys, state) |

Running the control plane on NixOS solves the hardest problem in edge deployments: **reproducible offline staging**. Before shipping the rack, an engineer populates the NixOS control node's store and OCI mirror from a pinned `flake.lock`, verifies every closure offline, and seals the system.

## NixOS as the Air-Gap Supply and Boot Plane

When the rack boots in a field site without internet access, `ops-edge` provides DNS, DHCP/iPXE boot images, Nix binary caching, and OCI container images on the local management VLAN (`10.200.0.0/24`).

```nix
# hosts/ops-edge.nix (air-gapped services excerpt)
{ config, pkgs, ... }:
{
  networking.interfaces.eth1.ipv4.addresses = [
    { address = "10.200.0.10"; prefixLength = 24; }
  ];

  # Local Nix binary cache for field rebuilds without upstream cache.nixos.org
  services.harmonia = {
    enable = true;
    signKeyPaths = [ config.sops.secrets."harmonia/signing_key".path ];
    settings.bind = "10.200.0.10:5000";
  };

  # Local OCI registry mirror for Talos system extensions and Kubernetes workloads
  services.zot = {
    enable = true;
    settings = {
      http = {
        address = "10.200.0.10";
        port = 5001;
      };
      storage.rootDirectory = "/persist/zot";
    };
  };

  # Local NTP stratum-1/2 fallback so TLS and Talos mTLS do not fail on clock drift
  services.chrony = {
    enable = true;
    extraConfig = ''
      local stratum 8
      allow 10.200.0.0/24
    '';
  };

  networking.firewall.interfaces.eth1.allowedTCPPorts = [ 5000 5001 8080 ];
  networking.firewall.interfaces.eth1.allowedUDPPorts = [ 67 69 123 ];
}
```

### Offline Bundle Transfer with `nix copy`

Before deployment, copy the exact NixOS closures and `devShell` tools from a connected build machine onto removable NVMe media or directly to `ops-edge`:

```bash
# Export the complete edge-ops closure to portable media
nix copy --to "file:///mnt/airgap-store?compression=zstd" .#nixosConfigurations.ops-edge.config.system.build.toplevel

# On ops-edge in the field: import and verify cryptographic signatures
nix copy --from "file:///mnt/airgap-store" /nix/store/...-nixos-system-ops-edge --no-check-sigs
nix store verify --all
```

> [!WARNING]
> Never use `--no-check-sigs` in production unless you are importing into a signed local cache (`harmonia`) with a pre-verified hardware medium. Prefer signing the export at build time with `nix store sign --key-file /path/to/cache-priv-key.pem --recursive`.

## Provisioning Proxmox VMs and Talos Nodes Declaratively

Pin `talosctl`, `kubectl`, `cilium-cli`, and `opentofu` in a Nix `devShell` on `ops-edge` so field operators never depend on random binary downloads:

```nix
# flake.nix (edge-ops devShell)
{
  outputs = { nixpkgs, ... }:
    let
      pkgs = import nixpkgs { system = "x86_64-linux"; };
    in
    {
      devShells.x86_64-linux.default = pkgs.mkShell {
        packages = with pkgs; [
          talosctl
          kubectl
          kubernetes-helm
          cilium-cli
          opentofu
          sops
          age
        ];
      };
    };
}
```

### Generating Air-Gapped Talos `machineconfig`

Point Talos's registry mirrors and NTP servers at `ops-edge` (`10.200.0.10`) using a strategic merge patch:

```yaml
# talos/patches/airgap-mirrors.yaml
machine:
  time:
    servers:
      - 10.200.0.10
  registries:
    mirrors:
      docker.io:
        endpoints:
          - http://10.200.0.10:5001
      ghcr.io:
        endpoints:
          - http://10.200.0.10:5001
      registry.k8s.io:
        endpoints:
          - http://10.200.0.10:5001
  network:
    interfaces:
      - interface: eth0
        mtu: 1400
```

Generate the final Talos configurations and apply them over the local management LAN:

```bash
# Generate base Talos secrets and configs, then apply air-gap patch
talosctl gen secrets -o secrets.yaml
talosctl gen config edge-cluster https://10.200.0.20:6443 \
  --with-secrets secrets.yaml \
  --config-patch @talos/patches/airgap-mirrors.yaml \
  --output-dir _out

# Apply to Talos nodes booted via Proxmox ISO or iPXE
talosctl apply-config --insecure --nodes 10.200.0.21 --file _out/controlplane.yaml
talosctl apply-config --insecure --nodes 10.200.0.31 --file _out/worker.yaml

# Bootstrap etcd and Kubernetes API on the first control-plane node
talosctl bootstrap --nodes 10.200.0.21 --talosconfig _out/talosconfig
```

> [!IMPORTANT]
> Encrypt `secrets.yaml` and `_out/talosconfig` immediately with `sops -e -i secrets.yaml`. Talos `secrets.yaml` contains the Kubernetes CA private key and etcd encryption keys; leaving it unencrypted on `ops-edge` compromises the entire cluster.

## Intermittent WAN Synchronization

When satellite or LTE backhaul becomes available, `ops-edge` establishes an outbound WireGuard tunnel to the central hub (`gw-01`) with `persistentKeepalive = 25`. Because the edge site initiates the connection, no inbound public IP or port forwarding is needed at the field location. Prometheus (`prometheus-agent`) on `ops-edge` buffers metrics locally during WAN blackouts and remote-writes compressed batches once `wg0` comes up.

## Failure-Mode Analysis

| Failure Mode | Symptom | Root Cause | Mitigation |
|---|---|---|---|
| Talos mTLS handshake failure on field power-on | `talosctl` returns `x509: certificate has expired or is not yet valid` | Hardware RTC drifted while disconnected from public NTP | Configure `services.chrony` on `ops-edge` with `local stratum 8` and point Talos `machine.time.servers` to `10.200.0.10` |
| Packet drops inside Kubernetes pods over WireGuard | Large HTTP/gRPC payloads stall while `ping` works | Outer WireGuard (`1420`) + inner Cilium VXLAN (`50` bytes) exceeds default `1500` MTU | Clamp Talos interface MTU to `1360`–`1400` and enable TCP MSS clamping on `ops-edge` |
| `nix rebuild` fails offline with `unable to download` | Flake input or substitution attempts to reach GitHub or `cache.nixos.org` | Missing `--offline` flag or uncached derivation | Pass `--option substitute false` or point `--substituters http://10.200.0.10:5000` and vendor all flake inputs |
| Proxmox local-lvm/ZFS pool fills to 100% | Talos worker nodes enter `DiskPressure` and pause | Unbounded container image layers and `zot` cache growth | Configure `zot` GC retention policies and Proxmox ZFS `quota`/`reservation` per VM |
