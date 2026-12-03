---
title: Lab 0A — Journey single-server (KVM + containers)
---
# Lab 0A — Journey single-server (KVM + containers)

A single Linux host with hardware virtualization (`/dev/kvm`) can run the entire NixOS lab topology: one dev/builder VM, multiple target VMs for `disko` and `deploy-rs` exercises, and lightweight `nixos-container` (`systemd-nspawn`) instances for rapid service iteration.

## Host prerequisites and sizing

| Resource | Minimum | Recommended | Notes |
| :--- | :--- | :--- | :--- |
| CPU | 4 cores with VT-x / AMD-V | 8+ cores / 16 threads | Verify `egrep -c '(vmx\|svm)' /proc/cpuinfo` > 0 |
| RAM | 16 GB | 32–64 GB | `nix-dev` needs 8–12 GB; target VMs need 2–4 GB each |
| Storage | 120 GB SSD/NVMe | 250+ GB NVMe | Separate `/var/lib/libvirt/images` on fast SSD |
| Hypervisor | `libvirtd` + `qemu-kvm` | `libvirtd` + `virtiofsd` | Works identically on Fedora, Ubuntu, Arch, or NixOS hosts |

Verify KVM acceleration and `libvirtd` socket access before creating networks:

```bash
ls -l /dev/kvm
virsh version
```

## Isolated lab network (`virbr-nixlab`)

Define a dedicated NAT bridge (`10.77.0.0/24`) with deterministic DHCP reservations so guest IP addresses never drift across reboots:

```xml
<!-- /tmp/nixlab-net.xml -->
<network>
  <name>nixlab</name>
  <forward mode="nat"/>
  <bridge name="virbr-nixlab" stp="on" delay="0"/>
  <domain name="nixlab.internal" localOnly="yes"/>
  <ip address="10.77.0.1" netmask="255.255.255.0">
    <dhcp>
      <range start="10.77.0.100" end="10.77.0.200"/>
      <host mac="52:54:00:77:00:10" name="nix-dev" ip="10.77.0.10"/>
      <host mac="52:54:00:77:00:20" name="nix-target-01" ip="10.77.0.20"/>
      <host mac="52:54:00:77:00:21" name="nix-target-02" ip="10.77.0.21"/>
    </dhcp>
  </ip>
</network>
```

Activate and autostart the network:

```bash
virsh net-define /tmp/nixlab-net.xml
virsh net-start nixlab
virsh net-autostart nixlab
```

## Provisioning KVM guests

### Dev/builder VM (`nix-dev`)

Boot the NixOS minimal ISO once to install `nix-dev` (or provision directly via `nixos-anywhere` once SSH is reachable on the live ISO):

```bash
qemu-img create -f qcow2 /var/lib/libvirt/images/nix-dev.qcow2 80G

virt-install \
  --name nix-dev \
  --memory 8192 \
  --vcpus 4 \
  --cpu host-passthrough \
  --disk path=/var/lib/libvirt/images/nix-dev.qcow2,format=qcow2,bus=virtio,discard=unmap \
  --network network=nixlab,model=virtio,mac=52:54:00:77:00:10 \
  --os-variant nixos-unstable \
  --boot uefi \
  --graphics none \
  --console pty,target_type=serial \
  --cdrom /var/lib/libvirt/images/nixos-minimal-x86_64-linux.iso
```

> [!TIP]
> Pass `console=ttyS0,115200` on the ISO kernel command line if you use `--graphics none`, or omit `--graphics none` and connect with `virt-viewer` during the initial installation.

### Ephemeral target VMs (`nix-target-01`)

For target VMs that will be wiped and reprovisioned repeatedly with `disko` and `nixos-anywhere`, keep disks smaller (30 GB) and take a clean baseline snapshot immediately after booting the live ISO or base install:

```bash
# Snapshot the clean guest state before testing destructive disko or rollback labs
virsh snapshot-create-as nix-target-01 clean-base "Baseline before disko/deploy-rs"

# Revert in seconds after a failed partitioning or Stage-1 experiment
virsh snapshot-revert nix-target-01 clean-base
```

## Lightweight `nixos-container` instances

When testing systemd services, reverse proxies, or firewall rules without waiting for full KVM boot cycles, declarative NixOS containers (`systemd-nspawn`) start in under two seconds inside `nix-dev`:

```nix
# Inside nix-dev configuration
containers.web-lab = {
  autoStart = true;
  privateNetwork = true;
  hostAddress = "10.250.0.1";
  localAddress = "10.250.0.2";
  config = { pkgs, ... }: {
    services.nginx.enable = true;
    networking.firewall.allowedTCPPorts = [ 80 ];
    system.stateVersion = "25.05";
  };
};
```

Inspect and enter the container from `nix-dev`:

```bash
sudo nixos-container list
sudo nixos-container root-login web-lab
```

## Shared local binary cache loop

To avoid compiling packages multiple times across `nix-dev` and target VMs, run Harmonia on `nix-dev` (`10.77.0.10:5000`) and add it to every target VM's `nix.settings`:

```nix
nix.settings = {
  substituters = [
    "http://10.77.0.10:5000"
    "https://cache.nixos.org"
  ];
  trusted-public-keys = [
    "nix-dev:REPLACE_WITH_BASE64_PUBLIC_KEY="
    "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
  ];
};
```

> [!NOTE]
> Generate the Harmonia signing keypair with `nix-store --generate-binary-cache-key nix-dev /var/lib/harmonia/secret.key /var/lib/harmonia/public.key` and keep `secret.key` readable only by the `harmonia` service user.

## Failure-mode analysis

| Failure mode | Cause | Fix |
| :--- | :--- | :--- |
| Guest has no internet through `virbr-nixlab` | Host `nftables` or `firewalld` drops forwarded bridge packets | On Fedora, assign `virbr-nixlab` to the `libvirt` firewalld zone; on NixOS, enable `networking.nat.internalInterfaces = [ "virbr-nixlab" ]` |
| `virt-install --boot uefi` fails to start | Missing `OVMF` / `edk2-ovmf` firmware package on host | Install `edk2-ovmf` (Fedora/Ubuntu) or set `virtualisation.libvirtd.qemu.ovmf.enable = true` (NixOS) |
| `nixos-container` loses network connectivity | Host `systemd-networkd` vs `NetworkManager` conflict on `ve-*` interfaces | Set `networking.useNetworkd = true` or mark `ve-*` unmanaged in NetworkManager |
| Host disk fills from qcow2 snapshots | Repeated `virsh snapshot-create-as` without pruning | List with `virsh snapshot-list` and delete stale snapshots with `virsh snapshot-delete` |
