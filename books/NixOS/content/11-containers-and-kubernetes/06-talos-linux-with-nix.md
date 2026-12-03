---
title: Talos Linux from a Nix Flake
---

# Talos Linux from a Nix Flake

Talos Linux strips away SSH, interactive shells, and mutable package managers, exposing a single declarative gRPC API (`talosctl`) for managing Kubernetes nodes on bare metal, VMs, and cloud instances. Because the node operating system itself is immutable, operational drift shifts to the workstation and CI tooling: mismatched `talosctl` versions, unpinned Talos Image Factory system extensions, and hand-edited `controlplane.yaml` files that diverge across clusters.

Managing Talos from a Nix flake closes this gap. Nix pins the exact `talosctl`, `talhelper`, `kubectl`, and `cilium-cli` binaries in `flake.lock`, generates node configurations from typed Nix attribute sets, pins Image Factory schematic IDs, and runs offline `talosctl validate` checks before any configuration is applied to a cluster.

## Pinning Cluster Tooling and Image Factory Schematics

Talos 1.8–1.10+ distributes custom kernel arguments and system extensions (such as `siderolabs/iscsi-tools`, `siderolabs/qemu-guest-agent`, or `siderolabs/nvidia-open-gpu-kernel-modules`) through the Talos Image Factory, which hashes a schematic YAML into a content-addressed schematic ID. Treating that schematic ID and Talos version as Nix bindings keeps installer URLs consistent across initial provisioning, PXE boot, and in-place upgrades.

```nix
{
  description = "Talos Linux cluster management flake";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = nixpkgs.legacyPackages.${system};
        yamlFormat = pkgs.formats.yaml { };

        talosVersion = "v1.9.5";
        kubernetesVersion = "v1.32.2";
        # Schematic ID from factory.talos.dev for qemu-guest-agent + iscsi-tools
        schematicId = "376567988ad370138ad8b2698212367b8edcb69b5fd68c80be1f2ec7d603b4ba";
        installerImage = "factory.talos.dev/installer/${schematicId}:${talosVersion}";

        talconfig = yamlFormat.generate "talconfig.yaml" {
          clusterName = "prod-eu-1";
          inherit talosVersion kubernetesVersion;
          endpoint = "https://10.20.0.10:6443";
          cniConfig.name = "none"; # Managed by Cilium

          nodes = [
            {
              hostname = "cp-01";
              ipAddress = "10.20.0.11";
              controlPlane = true;
              installDisk = "/dev/nvme0n1";
              talosImageURL = "factory.talos.dev/installer/${schematicId}";
              networkInterfaces = [{
                interface = "eth0";
                dhcp = false;
                addresses = [ "10.20.0.11/24" ];
                routes = [{ network = "0.0.0.0/0"; gateway = "10.20.0.1"; }];
                vip.ip = "10.20.0.10";
              }];
            }
            {
              hostname = "wk-01";
              ipAddress = "10.20.0.21";
              controlPlane = false;
              installDisk = "/dev/nvme0n1";
              talosImageURL = "factory.talos.dev/installer/${schematicId}";
              networkInterfaces = [{
                interface = "eth0";
                dhcp = false;
                addresses = [ "10.20.0.21/24" ];
                routes = [{ network = "0.0.0.0/0"; gateway = "10.20.0.1"; }];
              }];
            }
          ];

          controlPlane.patches = [
            (builtins.toJSON {
              cluster.proxy.disabled = true; # Cilium kube-proxy replacement
              machine.features.kubePrism = {
                enabled = true;
                port = 7445;
              };
            })
          ];
        };
      in {
        devShells.default = pkgs.mkShell {
          packages = with pkgs; [
            talosctl
            talhelper
            kubectl
            cilium-cli
            sops
            age
          ];
          shellHook = ''
            export TALOSCONFIG="$PWD/clusterconfig/talosconfig"
          '';
        };

        packages.talconfig = talconfig;
      });
}
```

> [!IMPORTANT]
> Never store `talsecret.yaml` (which contains Kubernetes CA keys, etcd certificates, and Talos API trustd tokens) in `/nix/store`. Keep secrets encrypted in Git with `sops` (`talsecret.sops.yaml`) and render final node configs in a temporary working directory inside your devShell or CI job.

## Generating and Validating Node Configurations

With `talconfig.yaml` generated from Nix and `talsecret.sops.yaml` managed by SOPS, wrap generation and validation in reproducible scripts or flake apps.

### Initial Secret Generation and Encryption

```bash
# Generate cluster secrets once and encrypt immediately with SOPS + age
talhelper gensecret > talsecret.yaml
sops --encrypt --in-place talsecret.yaml
mv talsecret.yaml talsecret.sops.yaml
```

### Rendering and Validating Machine Configs

Add a flake check that exercises `talosctl validate` against a dummy secret so structural errors in `talconfig.yaml` or machine patches fail `nix flake check` offline:

```nix
checks.validate-talos = pkgs.runCommand "validate-talos-config" {
  nativeBuildInputs = [ pkgs.talosctl pkgs.talhelper ];
} ''
  mkdir -p work
  cp ${talconfig} work/talconfig.yaml
  cd work
  talhelper gensecret > talsecret.yaml
  talhelper genconfig --secret-file talsecret.yaml --out-dir out
  for cfg in out/*.yaml; do
    if [ "$(basename "$cfg")" != "talosconfig" ]; then
      talosctl validate --config "$cfg" --mode metal
    fi
  done
  touch "$out"
'';
```

Running `talosctl validate --mode metal` inside the Nix sandbox verifies YAML schema compliance, network interface structure, and disk selectors without network access or real cluster credentials.

## PXE Booting Talos from a NixOS Provisioner Host

On bare metal, a NixOS host on the management VLAN can serve Talos PXE/iPXE boot artifacts (kernel and initramfs pinned from Image Factory) directly using `dnsmasq` and `nginx`:

```nix
{ pkgs, ... }:

let
  talosVersion = "v1.9.5";
  schematicId = "376567988ad370138ad8b2698212367b8edcb69b5fd68c80be1f2ec7d603b4ba";

  talosKernel = pkgs.fetchurl {
    url = "https://factory.talos.dev/image/${schematicId}/${talosVersion}/kernel-amd64";
    hash = "sha256-0000000000000000000000000000000000000000000000000000000000000000";
  };

  talosInitramfs = pkgs.fetchurl {
    url = "https://factory.talos.dev/image/${schematicId}/${talosVersion}/initramfs-amd64.xz";
    hash = "sha256-0000000000000000000000000000000000000000000000000000000000000000";
  };

  ipxeScript = pkgs.writeText "boot.ipxe" ''
    #!ipxe
    kernel http://10.20.0.2/talos/kernel-amd64 talos.platform=metal slab_nomerge init_on_alloc=1 console=ttyS0,115200
    initrd http://10.20.0.2/talos/initramfs-amd64.xz
    boot
  '';
in
{
  services.nginx = {
    enable = true;
    virtualHosts."pxe.internal" = {
      listen = [{ addr = "10.20.0.2"; port = 80; }];
      locations."/talos/kernel-amd64".alias = "${talosKernel}";
      locations."/talos/initramfs-amd64.xz".alias = "${talosInitramfs}";
      locations."/boot.ipxe".alias = "${ipxeScript}";
    };
  };
}
```

Because `talosKernel` and `talosInitramfs` are fixed-output Nix derivations, bare-metal nodes always boot bit-for-bit identical Talos images even if an upstream mirror is temporarily unreachable.

## Failure Modes and Mitigations

### Extension Stripping During `talosctl upgrade`

Running `talosctl upgrade --image ghcr.io/siderolabs/installer:v1.9.5` on a node that originally booted with `iscsi-tools` or NVIDIA extensions replaces the OS image with the generic installer and silently removes all system extensions on reboot, breaking storage or GPU pods.

- **Fix**: Derive the upgrade command directly from the flake's `installerImage` variable (`factory.talos.dev/installer/${schematicId}:${talosVersion}`), and expose a `talos-upgrade` script via `pkgs.writeShellApplication` in the flake so operators never type image URLs manually.

### Version Skew Between `talosctl` and Cluster Nodes

Using a globally installed `talosctl` that is newer or older than the cluster's Talos OS version can cause gRPC schema errors during `apply-config` or `upgrade-k8s`.

- **Fix**: Pin `talosctl` inside `flake.nix` (using a pinned `nixpkgs` revision or an explicit overlay matching `talosVersion`) and run all cluster operations inside `nix develop`.

### Accidental Disk Wipe on Re-Apply

Setting `machine.install.wipe: true` in a shared machine patch wipes the installation disk if a node triggers an installer re-run.

- **Fix**: Omit `wipe: true` from declarative Nix configs; perform one-time disk wiping only during initial bootstrap or explicitly via `talosctl reset` when decommissioning a node.

## Related Topics

- [Service Mesh and Observability](05-service-mesh-observability.md) for configuring Cilium on `cniConfig.name = "none"` Talos clusters.
- [GitOps with Argo CD and Flux](04-gitops-argo-flux.md) for bootstrapping workloads onto a newly provisioned Talos cluster.
