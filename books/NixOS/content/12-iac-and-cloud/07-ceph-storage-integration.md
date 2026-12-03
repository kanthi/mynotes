---
title: Ceph Storage with Proxmox, NixOS, and Kubernetes
---

# Ceph Storage with Proxmox, NixOS, and Kubernetes

Ceph provides unified block (RBD), filesystem (CephFS), and object (RGW) storage across hyperconverged Proxmox VE clusters, standalone NixOS hosts, and Kubernetes workloads. Integrating all three requires strict separation between cluster/public networks, declarative Ceph client configuration on NixOS without leaking keyrings into `/nix/store`, and clean CSI ownership boundaries so Proxmox VMs and Kubernetes PersistentVolumes do not contend over pools or CRUSH rules.

## Cluster Architecture: Proxmox Hyperconverged Ceph

In a Proxmox VE + Ceph deployment, the Proxmox hypervisor nodes run the Ceph Monitors (`mon`), Managers (`mgr`), Metadata Servers (`mds` for CephFS), and OSD daemons (`osd`) on dedicated NVMe drives. NixOS VMs and Kubernetes clusters act as **external Ceph clients** or consume RBD-backed virtual disks presented through Proxmox.

```text
+-------------------------------------------------------------------+
| Proxmox VE + Ceph Cluster (10GbE/25GbE Cluster Network, MTU 9000) |
|  [pve01: mon/mgr/osd]  [pve02: mon/mgr/osd]  [pve03: mon/osd]     |
|   Pools:                                                          |
|    - pve-rbd      (Proxmox VM disks, replicated size=3 min_size=2)|
|    - k8s-rbd      (Kubernetes RWO PVCs via ceph-csi)              |
|    - shared-cephfs (NixOS & Kubernetes RWX shared volumes)        |
+-------------------+-------------------------+---------------------+
                    | Public Network (MTU 9000 / 1500)
        +-----------+-----------+-------------+
        v                       v             v
+---------------+       +---------------+   +--------------------+
| NixOS VM      |       | NixOS Host    |   | Kubernetes Cluster |
| (RBD via PVE) |       | (Kernel CephFS|   | (external ceph-csi |
|               |       |  / RBD mount) |   |  RWO + RWX PVCs)   |
+---------------+       +---------------+   +--------------------+
```

### Pool Isolation and CRUSH Rules

Create dedicated pools and least-privilege CephX client keys per consumer instead of sharing `client.admin`:

```bash
# On a Proxmox Ceph monitor node
ceph osd pool create k8s-rbd 64 64 replicated
ceph osd pool application enable k8s-rbd rbd
rbd pool init k8s-rbd

# Dedicated CephX user scoped strictly to k8s-rbd
ceph auth get-or-create client.k8s-csi \
  mon 'profile rbd' \
  osd 'profile rbd pool=k8s-rbd' \
  mgr 'profile rbd pool=k8s-rbd'
```

For CephFS shared between NixOS hosts and Kubernetes RWX volumes:

```bash
ceph fs volume create shared-fs
ceph auth get-or-create client.nixos-cephfs \
  mon 'allow r' \
  mds 'allow rw fsname=shared-fs' \
  osd 'allow rw tag cephfs data=shared-fs'
```

## Declarative Ceph Clients on NixOS

NixOS includes kernel RBD (`rbd`) and CephFS (`ceph`) modules plus userspace `pkgs.ceph-client`. Because `/etc/ceph/ceph.conf` can live in `/nix/store` safely while **keyrings must never enter `/nix/store`**, provision keyrings with `sops-nix` or `agenix` and reference their runtime path.

### Mounting CephFS on NixOS

```nix
# modules/storage/cephfs-client.nix
{ config, pkgs, ... }:
{
  environment.systemPackages = [ pkgs.ceph-client ];

  # Public ceph.conf (non-secret monitor endpoints and fsid)
  environment.etc."ceph/ceph.conf".text = ''
    [global]
    fsid = 8a7c4b2e-91d0-4f3a-b5e1-22c9a1004f11
    mon_host = 10.20.0.11:6789,10.20.0.12:6789,10.20.0.13:6789
    auth_cluster_required = cephx
    auth_service_required = cephx
    auth_client_required = cephx
  '';

  # Secret key decrypted at activation to /run/secrets/ceph/nixos_cephfs_secret
  sops.secrets."ceph/nixos_cephfs_secret" = {
    mode = "0400";
    owner = "root";
  };

  fileSystems."/mnt/shared" = {
    device = "10.20.0.11:6789,10.20.0.12:6789,10.20.0.13:6789:/volumes/nixos";
    fsType = "ceph";
    options = [
      "name=nixos-cephfs"
      "secretfile=${config.sops.secrets."ceph/nixos_cephfs_secret".path}"
      "_netdev"
      "noatime"
      "nofail"
      "x-systemd.device-timeout=30s"
    ];
  };
}
```

> [!CAUTION]
> Never embed `key = AQ...` or `secret=...` inline in `fileSystems.*.options` or `environment.etc."ceph/ceph.client.*.keyring".text`. Anything in `configuration.nix` strings is serialized into `/nix/store/*.drv` and world-readable by any local user. Always use `secretfile=` pointing to a `sops-nix`/`agenix` runtime path (`0400`).

### Mapping Kernel RBD Devices Declaratively

For workloads needing raw block storage directly on bare-metal NixOS hosts (bypassing Proxmox), map RBD images via a `systemd` service before mounting:

```nix
# modules/storage/rbd-block.nix
{ config, pkgs, ... }:
{
  boot.kernelModules = [ "rbd" ];

  systemd.services.rbd-map-data = {
    description = "Map Ceph RBD image for /var/lib/app";
    wantedBy = [ "multi-user.target" ];
    after = [ "network-online.target" "sops-nix.service" ];
    wants = [ "network-online.target" ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = "${pkgs.ceph-client}/bin/rbd map nixos-rbd/app-data --id nixos-rbd --keyring ${config.sops.secrets."ceph/rbd_keyring".path}";
      ExecStop = "${pkgs.ceph-client}/bin/rbd unmap /dev/rbd/nixos-rbd/app-data";
    };
  };
}
```

## Kubernetes Integration (`ceph-csi` External Cluster)

When Kubernetes runs on NixOS VMs inside Proxmox (or bare-metal NixOS nodes), avoid running a nested Rook-Ceph cluster inside VMs on top of Proxmox Ceph (double replication wastes 6x–9x raw NVMe capacity and amplifies write latency). Instead, connect Kubernetes directly to the Proxmox Ceph cluster using `ceph-csi` in external mode.

1. **Extract cluster metadata** on Proxmox: `ceph fsid` and `ceph mon dump`.
2. **Deploy `ceph-csi-rbd` and `ceph-csi-cephfs`** into Kubernetes (via Helm or Nix-rendered manifests), storing the `client.k8s-csi` key in a Kubernetes `Secret` (or External Secrets Operator backed by Vault/OpenBao).
3. **Define a `StorageClass`** pointing to the dedicated `k8s-rbd` pool:

```yaml
# k8s/storageclass-ceph-rbd.yaml
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: ceph-rbd-nvme
provisioner: rbd.csi.ceph.com
parameters:
  clusterID: 8a7c4b2e-91d0-4f3a-b5e1-22c9a1004f11
  pool: k8s-rbd
  imageFeatures: layering,exclusive-lock,object-map,fast-diff
  csi.storage.k8s.io/provisioner-secret-name: csi-rbd-secret
  csi.storage.k8s.io/provisioner-secret-namespace: ceph-csi
  csi.storage.k8s.io/node-stage-secret-name: csi-rbd-secret
  csi.storage.k8s.io/node-stage-secret-namespace: ceph-csi
reclaimPolicy: Delete
allowVolumeExpansion: true
volumeBindingMode: Immediate
```

> [!NOTE]
> On NixOS Kubernetes worker nodes, `kubelet` and `csi-rbdplugin` require `rbd` kernel module support (`boot.kernelModules = [ "rbd" "ceph" ]`) and `pkgs.ceph-client` / `pkgs.util-linux` in the node's `systemd.services.kubelet.path` if the CSI node plugin invokes host mount utilities.

## Network Tuning and Jumbo Frames

Ceph replication traffic between OSDs should never share a 1GbE management interface with SSH or Kubernetes pod traffic.

- **Separate `public_network` and `cluster_network`**: Keep clients (Proxmox VMs, NixOS hosts, `ceph-csi`) on `public_network` and OSD-to-OSD replication/backfill on `cluster_network` (25GbE or bonded 10GbE).
- **Consistent MTU 9000**: Enable jumbo frames end-to-end on Proxmox physical NICs, Linux bridges/VLANs, ToR switches, and NixOS `systemd.network` links (`MTUBytes = "9000"`). Mixed MTU (9000 on OSDs, 1500 on a switch port) causes silent Ceph heartbeat timeouts and OSD flapping under load.

## Failure Modes and Recovery

- **OSD `full_ratio` lockup**: When a Ceph pool hits `nearfull` (85%) or `full` (95%), Ceph freezes all writes across the entire cluster, stalling Proxmox VMs and Kubernetes pods simultaneously. Configure Prometheus alerts on `ceph_osd_stat_bytes_used / ceph_osd_stat_bytes` at 75% and enforce `osd_pool_default_min_size = 2` with `size = 3` (never `size = 2, min_size = 1`, which risks data loss on single-disk failure during backfill).
- **Clock skew breaks Monitor quorum**: Ceph Monitors tolerate less than 50 ms of clock drift before raising `MON_CLOCK_SKEW` and dropping quorum. Enable `services.chrony` (or `systemd-timesyncd` against local PTP/NTP servers) identically on all Proxmox hosts and NixOS storage clients.
- **Stale RBD `exclusive-lock` after ungraceful node loss**: If a NixOS Kubernetes node panics, its `rbd` blocklock remains held until Ceph's `osd_blacklist` / `blocklist` expires or `kubelet` fences the volume attachment. Deploy a PodDisruptionBudget-aware node fencing controller or keep `ceph-csi` `rbd` `exclusive-lock` + `mounter: rbd-nbd` / kernel `rbd` with active watch-notify timeouts.
- **Missing `_netdev` on NixOS `fileSystems`**: Mounting CephFS without `_netdev` and `nofail` causes Stage 2 boot to hang indefinitely if the Ceph monitors are unreachable during a datacenter power-up.
