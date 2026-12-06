---
title: Cloud Provider Configuration
---

# Cloud Provider Configuration

Running NixOS in public clouds requires aligning NixOS's declarative system activation with each provider's hypervisor drivers, metadata services, storage attachments, and bootloaders. Rather than baking snowflake AMIs with Packer and shell scripts, NixOS evaluates cloud-specific modules in `nixpkgs` (`amazon-image.nix`, `google-compute-image.nix`, `azure-image.nix`) to produce deterministic disk images and runtime configurations directly from a flake.

## Cloud Image Modules vs. Runtime Configuration

A cloud deployment separates into two distinct phases:

1. **Image synthesis (`system.build.*`)**: Produces a bootable artifact (`.vhd`, `.raw`, `.qcow2`, or `.tar.gz`) containing the initial closure, kernel, VirtIO/NVMe/ENA/mana drivers, and a first-boot metadata client.
2. **Runtime system configuration**: The ongoing `nixosConfigurations.<host>` evaluated for `nixos-rebuild`, `deploy-rs`, or `colmena` after the instance is live.

Both phases should import the same provider module so that switching generations on a live instance never drops hypervisor drivers, serial consoles, or cloud-init/metadata networking.

```nix
# modules/cloud/aws-base.nix
{ modulesPath, pkgs, ... }:
{
  imports = [
    "${modulesPath}/virtualisation/amazon-image.nix"
  ];

  # Enforce IMDSv2 and predictable NVMe/ENA naming
  ec2.efi = true;

  boot.kernelParams = [
    "console=ttyS0,115200n8"
    "nvme_core.io_timeout=4294967295"
  ];

  services.openssh = {
    enable = true;
    settings = {
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
      PermitRootLogin = "prohibit-password";
    };
  };

  # Ensure SSM / AWS CLI diagnostics are available without mutable installs
  environment.systemPackages = [ pkgs.awscli2 ];
}
```

> [!NOTE]
> `amazon-image.nix` sets `ec2.hvm = true` and configures `amazon-init` or `cloud-init` depending on `amazonImage.format` and options. Setting `ec2.efi = true` targets modern Nitro-based instances (`t3`, `m6i`, `c7g`) using UEFI GPT partitioning rather than legacy BIOS MBR.

## Building Deterministic Cloud Images

Add `nixos-generators` or use `nixpkgs` built-in image builders directly in `flake.nix` to build uploadable artifacts for AWS, GCP, Azure, and Hetzner Cloud.

```nix
# flake.nix (excerpt)
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
  };

  outputs = { self, nixpkgs }:
    let
      mkImage = system: module: (nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [
          module
          {
            system.stateVersion = "25.11";
            nix.settings.experimental-features = [ "nix-command" "flakes" ];
          }
        ];
      }).config.system.build;
    in
    {
      packages.x86_64-linux = {
        aws-efi-image = (mkImage "x86_64-linux" ./modules/cloud/aws-base.nix).amazonImage;
        gcp-image = (mkImage "x86_64-linux" ./modules/cloud/gcp-base.nix).googleComputeImage;
        azure-image = (mkImage "x86_64-linux" ./modules/cloud/azure-base.nix).azureImage;
      };

      packages.aarch64-linux = {
        aws-graviton-image = (mkImage "aarch64-linux" ./modules/cloud/aws-base.nix).amazonImage;
      };
    };
}
```

Build the image on a Linux builder (or via remote Linux builder from macOS):

```bash
nix build .#aws-efi-image
ls -lh result/
```

## Provider-Specific Configurations

### AWS EC2 (x86_64 and Graviton aarch64)

AWS Nitro instances expose EBS volumes as NVMe devices (`/dev/nvme0n1`, `/dev/nvme1n1`) rather than `/dev/xvda`, and network interfaces via `ena`. `amazon-image.nix` includes the necessary `boot.initrd.availableKernelModules` (`nvme`, `ena`, `xen-blkfront`).

For attached data volumes, mount by filesystem UUID or label rather than NVMe device index, because Nitro enumerates NVMe namespaces asynchronously during boot:

```nix
fileSystems."/var/lib/postgresql" = {
  device = "/dev/disk/by-label/pgdata";
  fsType = "xfs";
  options = [ "noatime" "nofail" "x-systemd.device-timeout=30s" ];
};
```

> [!WARNING]
> Always add `"nofail"` and `"x-systemd.device-timeout=30s"` to non-root cloud block mounts. If an EBS volume fails to attach or is detached during maintenance, a blocking `fileSystems` entry drops the instance into an unreachable emergency shell in Stage 2.

### Google Cloud Platform (GCP)

GCP Compute Engine requires `google-guest-agent` for OS Login, metadata-driven SSH key synchronization, and instance-level network route management:

```nix
# modules/cloud/gcp-base.nix
{ modulesPath, ... }:
{
  imports = [
    "${modulesPath}/virtualisation/google-compute-image.nix"
  ];

  services.google-guest-agent.enable = true;
  networking.usePredictableInterfaceNames = false;

  # Allow GCP health checks and IAP SSH forwarding
  networking.firewall.allowedTCPPorts = [ 22 ];
}
```

Upload the resulting `.tar.gz` from `googleComputeImage` to a GCS bucket and register it as a Compute Engine image:

```bash
nix build .#gcp-image
gsutil cp result/nixos-image-*.raw.tar.gz gs://my-org-nixos-images/nixos-25.11.tar.gz
gcloud compute images create nixos-25-11-base \
  --source-uri=gs://my-org-nixos-images/nixos-25.11.tar.gz \
  --guest-os-features=UEFI_COMPATIBLE,VIRTIO_SCSI_MULTIQUEUE,GVNIC
```

### Microsoft Azure

Azure requires `waagent` (the Azure Linux Agent) for provisioning handshakes, ephemeral resource disk formatting, and VM extension reporting, plus a fixed-size VPC-aligned `.vhd` image:

```nix
# modules/cloud/azure-base.nix
{ modulesPath, ... }:
{
  imports = [
    "${modulesPath}/virtualisation/azure-image.nix"
  ];

  services.waagent.enable = true;
  virtualisation.azure.acceleratedNetworking = true;
}
```

### Hetzner Cloud and Bare-Metal VPS Providers

Providers like Hetzner Cloud do not require a bespoke cloud-image module when you provision via `nixos-anywhere` over their rescue system or attach a standard ISO. Use `qemu-guest.nix` and `disko` for declarative GPT/UEFI + ext4/ZFS partitioning:

```nix
# modules/cloud/hetzner-base.nix
{ modulesPath, ... }:
{
  imports = [
    "${modulesPath}/profiles/qemu-guest.nix"
  ];

  boot.loader.grub = {
    enable = true;
    efiSupport = true;
    device = "nodev";
  };
  boot.loader.efi.canTouchEfiVariables = false;

  services.qemuGuest.enable = true;
  networking.useDHCP = false;
  systemd.network.enable = true;
}
```

> [!IMPORTANT]
> On virtualized cloud instances where UEFI NVRAM writes are restricted or ephemeral across live migrations, set `boot.loader.efi.canTouchEfiVariables = false` (or `systemd-boot` with removable fallback path) so `nixos-rebuild` never fails trying to call `efibootmgr`.

## Cloud-Init vs. Declarative NixOS Configuration

Using `cloud-init` on NixOS creates an awkward split-brain if `cloud-init` is allowed to manage users, packages, or `/etc/ssh/sshd_config`. Restrict `cloud-init` strictly to first-boot instance metadata:

1. **Injecting initial SSH authorized keys** (if not baked into the image or fetched via OS Login / Tailscale SSH).
2. **Reading user-data** to pass non-secret bootstrap tags (region, cluster name, environment) or an age-encrypted bootstrap token.
3. **Resizing the root partition** on first boot (`growpart` / `boot.growPartition = true`).

Disable `cloud-init` package and user-mutating modules in NixOS so `cloud-init` never attempts `apt`/`dnf` or overwrites declarative `users.users` definitions:

```nix
services.cloud-init = {
  enable = true;
  network.enable = true;
  settings = {
    cloud_init_modules = [
      "migrator"
      "seed_random"
      "bootcmd"
      "write-files"
      "growpart"
      "resizefs"
      "set_hostname"
      "ssh"
    ];
    cloud_config_modules = [ ];
    cloud_final_modules = [ ];
  };
};
```

For production fleets, an even cleaner pattern is skipping `cloud-init` user-data entirely: bake a minimal NixOS base image with a known SSH deployment key (or WireGuard/Tailscale pre-auth) and push the full host configuration immediately via [OpenTofu Integration](02-opentofu-integration.md) or [Fleet Deployments with Colmena](../13-platform-engineering/09-fleet-deployments-colmena.md).

## Failure Modes and Diagnostics

- **IMDSv2 hop limit exhaustion**: On AWS EC2 with Docker/Podman/Kubernetes pods running on the host, the default IMDSv2 `http_put_response_hop_limit = 1` blocks containers from reaching `169.254.169.254`, while `cloud-init` or `amazon-init` on the host still works. Conversely, raising the hop limit to `2` exposes instance IAM credentials to every container. Keep `hop_limit = 1` and issue workload identities via OIDC/SPIFFE.
- **Root filesystem fails to grow after volume expansion**: Cloud providers expand the block device, not the partition table or filesystem. Ensure `boot.growPartition = true` is set; NixOS runs `growpart` and `resize2fs`/`xfs_growfs` in Stage 1/early boot before mounting `/`.
- **Serial console blind spots**: When an instance fails Stage 1 boot (missing NVMe/VirtIO module or bad `fileSystems` UUID), SSH never starts. Always include `console=ttyS0,115200n8` (or `ttyAMA0` on ARM64) in `boot.kernelParams` so provider serial consoles capture kernel panics and `systemd` logs.
- **Hardcoded `ens3` / `eth0` interface names**: Kernel upgrades or hypervisor changes (e.g., switching from `ixgbevf` to `ena` or `virtio_net` to `gvnic`) rename network interfaces. Match interfaces in `systemd.network` by MAC address or driver (`Match.Type = "ether"`) rather than fragile interface names.

## Provider images and OpenStack metadata

NixOS can be built into an image for an OpenStack environment, but the image must include the provider's expected boot mode, cloud-init or metadata agent, network configuration, and disk layout. Keep the image generation reproducible and separate provider-specific settings from shared host modules. Validate launch, console access, metadata delivery, and resizing in the target cloud before treating the artifact as portable across OpenStack deployments. Example: [NixOS images for OpenStack](https://www.cloudnull.io/2024/04/nixos-openstack/).
