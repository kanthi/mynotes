---
title: Proxmox VE Templates and OpenTofu Rollout
---

# Proxmox VE Templates and OpenTofu Rollout

Automating Proxmox VE with NixOS eliminates manual ISO clicking and mutable cloud-image patching. Nix builds deterministic VMA/qcow2 VM templates and LXC rootfs tarballs directly from a flake, while OpenTofu (`bpg/proxmox` provider) provisions clones, attaches VirtIO-SCSI storage and VLANs, injects first-boot cloud-init metadata, and hands off live hosts to `colmena` or `nixos-rebuild`.

## Building Deterministic Proxmox VM and LXC Images

`nixpkgs` ships dedicated virtualisation modules for both Proxmox KVM virtual machines (`proxmox-image.nix`) and Proxmox LXC containers (`proxmox-lxc.nix`).

### KVM VM Image (`VMA` / `qcow2`)

`proxmox-image.nix` produces a `.vma.zst` archive (`system.build.VMA`) that Proxmox restores natively via `qmrestore` with preconfigured VirtIO-SCSI controllers, serial console, and `qemu-guest-agent`.

```nix
# modules/proxmox/vm-template.nix
{ modulesPath, pkgs, ... }:
{
  imports = [
    "${modulesPath}/virtualisation/proxmox-image.nix"
  ];

  proxmox = {
    qemuConf = {
      cores = 2;
      memory = 2048;
      scsihw = "virtio-scsi-single";
      net0 = "virtio=00:00:00:00:00:00,bridge=vmbr0,firewall=1";
      bios = "ovmf";
      ostype = "l26";
    };
  };

  services.qemuGuest.enable = true;

  # Allow cloud-init only for first-boot IP, hostname, and SSH key injection
  services.cloud-init = {
    enable = true;
    network.enable = true;
    settings = {
      cloud_init_modules = [
        "seed_random"
        "growpart"
        "resizefs"
        "set_hostname"
        "ssh"
      ];
      cloud_config_modules = [ ];
      cloud_final_modules = [ ];
    };
  };

  boot.growPartition = true;

  services.openssh = {
    enable = true;
    settings.PasswordAuthentication = false;
  };

  environment.systemPackages = with pkgs; [
    curl
    htop
    jq
  ];

  system.stateVersion = "25.11";
}
```

Build and register the template on a Proxmox node:

```bash
nix build .#packages.x86_64-linux.proxmox-vma
scp result/*.vma.zst root@pve01.lab.internal:/var/lib/vz/dump/nixos-25.11-template.vma.zst
ssh root@pve01.lab.internal '
  qmrestore /var/lib/vz/dump/nixos-25.11-template.vma.zst 9000 --storage local-lvm --unique &&
  qm set 9000 --name nixos-25-11-tpl --ide2 local-lvm:cloudinit &&
  qm template 9000
'
```

> [!TIP]
> Pass `--unique` to `qmrestore` when recreating a template VM so Proxmox generates fresh MAC addresses, or clear the MAC address before converting to a template. Reused MAC addresses across clones cause ARP collisions on `vmbr0`.

### LXC Container Tarball

For lightweight workloads that do not require kernel isolation, `proxmox-lxc.nix` builds a `.tar.xz` rootfs (`system.build.tarball`):

```nix
# modules/proxmox/lxc-template.nix
{ modulesPath, ... }:
{
  imports = [
    "${modulesPath}/virtualisation/proxmox-lxc.nix"
  ];

  proxmoxLXC = {
    privileged = false;
    manageNetwork = false;
  };

  services.openssh.enable = true;
  system.stateVersion = "25.11";
}
```

Upload the resulting tarball to `/var/lib/vz/template/cache/nixos-25.11-x86_64.tar.xz` on Proxmox and reference it as `ostemplate` in OpenTofu.

## Driving Proxmox VE with OpenTofu (`bpg/proxmox`)

The `bpg/proxmox` provider supports modern Proxmox VE 8.x/9.x APIs, cloud-init drives, PCIe passthrough, and `discard` / `iothread` disk options. Package OpenTofu and providers via Nix (see [OpenTofu Integration](02-opentofu-integration.md)) so every operator runs the exact same provider binary.

```hcl
# infra/proxmox/providers.tf
terraform {
  required_version = ">= 1.8.0"
  required_providers {
    proxmox = {
      source  = "bpg/proxmox"
      version = "~> 0.78"
    }
  }
}

provider "proxmox" {
  endpoint  = var.proxmox_endpoint
  api_token = var.proxmox_api_token
  insecure  = false

  ssh {
    agent    = true
    username = "terraform"
  }
}
```

Clone the NixOS template into a production VM with VirtIO-SCSI `discard = "on"` (essential for thin-provisioned LVM/ZFS/Ceph RBD storage) and `iothread = true`:

```hcl
# infra/proxmox/vms.tf
resource "proxmox_virtual_environment_vm" "k8s_worker" {
  for_each = var.workers

  name        = each.key
  node_name   = each.value.pve_node
  vm_id       = each.value.vm_id
  description = "Managed by OpenTofu + NixOS"

  clone {
    vm_id = 9000
    full  = true
  }

  agent {
    enabled = true
    timeout = "2m"
  }

  cpu {
    cores = each.value.cores
    type  = "host"
  }

  memory {
    dedicated = each.value.memory_mb
  }

  scsi_hardware = "virtio-scsi-single"

  disk {
    datastore_id = each.value.datastore
    interface    = "scsi0"
    size         = each.value.disk_gb
    discard      = "on"
    iothread     = true
    ssd          = true
  }

  network_device {
    bridge  = "vmbr0"
    vlan_id = each.value.vlan_id
    model   = "virtio"
  }

  initialization {
    datastore_id = each.value.datastore
    ip_config {
      ipv4 {
        address = "${each.value.ip}/24"
        gateway = var.gateway_ip
      }
    }
    dns {
      servers = var.dns_servers
    }
    user_account {
      username = "deploy"
      keys     = [var.deploy_ssh_pubkey]
    }
  }

  lifecycle {
    ignore_changes = [
      clone,
      initialization[0].user_account,
    ]
  }
}
```

> [!IMPORTANT]
> Set `ignore_changes` on `clone` and `initialization[0].user_account` once the VM is provisioned, or use a dedicated Day-2 NixOS deployment tool (`colmena` / `nixos-rebuild`). Otherwise, rotating an SSH key in OpenTofu triggers unnecessary cloud-init disk replacement or VM recreation.

## Automated Template Pipelines and Day-2 NixOS Rollout

Once OpenTofu finishes creating the VM and reports its IP via `qemu-guest-agent`, transition immediately from template state to the host's dedicated NixOS configuration:

```bash
tofu apply -auto-approve
tofu output -json worker_ips | jq -r 'to_entries[] | "\(.key) \(.value)"' | while read -r host ip; do
  nixos-rebuild switch --flake ".#${host}" --target-host "deploy@${ip}" --sudo
done
```

For fleets larger than a handful of VMs, replace the loop with [Fleet Deployments with Colmena](../13-platform-engineering/09-fleet-deployments-colmena.md) consuming OpenTofu's JSON output as its node list.

### Alternative: Zero-Template `nixos-anywhere` Rollout

If maintaining Proxmox templates adds unwanted CI overhead, OpenTofu can boot VMs from a stock Debian cloud image or live ISO and hand off to `nixos-anywhere` with `disko` partitioning. That trades slightly slower provisioning (2–4 minutes per VM instead of 20 seconds for a linked/full clone) for zero template storage management.

## Failure Modes and Hardening

- **QEMU guest agent timeout during `tofu apply`**: If `services.qemuGuest.enable = true` is omitted from the template or `virtio_console` is missing in initrd, OpenTofu blocks waiting for an IP address until `agent.timeout` expires. Always verify `qm agent <vmid> ping` succeeds on the template before cloning.
- **Cloud-init race with `systemd-networkd`**: When both `networking.dhcp` and `services.cloud-init.network.enable = true` are active, `systemd-networkd` may race with cloud-init's generated `/etc/systemd/network/` units. Disable `networking.useDHCP` when cloud-init manages the primary interface, or use static DHCP reservations keyed on MAC address and disable `cloud-init.network.enable`.
- **Bloated thin pools / Ceph RBD images**: Without `discard = "on"` on the Proxmox `disk` block and `services.fstrim.enable = true` inside NixOS, deleted Nix store paths (`nix-collect-garbage`) are never reclaimed on the underlying Proxmox storage. Enable both in every VM template.
- **Proxmox API token privilege creep**: Do not grant the OpenTofu API token `Administrator` on `/`. Create a dedicated `opentofu@pve` role with `VM.Allocate`, `VM.Clone`, `VM.Config.*`, `VM.PowerMgmt`, `Datastore.AllocateSpace`, and `SDN.Use` scoped to the target pool.

## Running Proxmox VE itself on NixOS

There are community projects that package the Proxmox VE hypervisor as NixOS modules. This reverses the more common arrangement where NixOS provisions guests on a separate Proxmox host. The approach can make the hypervisor configuration declarative, but the project described in this source was experimental, limited to `x86_64-linux`, and not ready for production clusters or high availability. Pin the exact supported nixpkgs release and account for the project's binary cache before evaluating it.

Network configuration has two distinct layers: a Proxmox option may make a bridge visible in the web interface, while NixOS must still create and configure that bridge at the operating-system level. Persistent hosts also need Proxmox state directories included in the impermanence policy. Validate VM boot, management access, storage, and recovery on disposable hardware before relying on this design; do not infer cluster support from a working single host.

Source project: [Proxmox VE packaged for NixOS](https://github.com/SaumonNet/proxmox-nixos).

