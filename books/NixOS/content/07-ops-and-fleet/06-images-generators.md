---
title: Images with nixos-generators
---

# Images with nixos-generators

Installing NixOS onto bare metal with `nixos-anywhere` works well for dedicated servers, but cloud auto-scaling groups, Proxmox templates, air-gapped rescue USBs, and Raspberry Pi SD cards require pre-built disk images. `nixos-generators` turns any NixOS module set into bootable artifacts—QCOW2, VMDK, AMI, Proxmox VMA, raw EFI, ISO, or SD card images—from the same codebase that manages your live hosts.

## How Image Generation Works

Every NixOS image format is ultimately a derivation in `nixpkgs` (`nixos/modules/installer/` and `nixos/modules/virtualisation/`). `nixos-generators` provides a thin, uniform wrapper around those upstream builders so you can target multiple formats without rewriting boilerplate image modules for each hypervisor or cloud provider.

In 2025–2026 workflows, you have two ways to invoke it:

- **`nixos-generators.nixosGenerate`** in a flake's `packages` output to build standalone image derivations.
- **`nixos-generators.nixosModules.all-formats`** inside a `nixosConfigurations.<name>` definition, which exposes `config.formats.<format>` alongside `config.system.build.toplevel`.

### Exposing Images in `flake.nix`

The following flake builds a Proxmox VM template, a live rescue ISO, and an Amazon EC2 image from a shared base configuration:

```nix
# flake.nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
    nixos-generators = {
      url = "github:nix-community/nixos-generators";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, nixos-generators, ... }:
  let
    system = "x86_64-linux";
    baseModule = ./modules/image-base.nix;
  in
  {
    packages.${system} = {
      proxmox-template = nixos-generators.nixosGenerate {
        inherit system;
        format = "proxmox";
        modules = [ baseModule ];
      };

      rescue-iso = nixos-generators.nixosGenerate {
        inherit system;
        format = "iso";
        modules = [
          baseModule
          ./modules/rescue-tools.nix
        ];
      };

      aws-ami = nixos-generators.nixosGenerate {
        inherit system;
        format = "amazon";
        modules = [ baseModule ];
      };
    };
  };
}
```

Build any target directly with `nix build`:

```bash
nix build .#proxmox-template
ls -lh result/
```

Alternatively, attach `all-formats` to an existing `nixosConfiguration` so you can deploy to a running machine and also build a matching VM image from the exact same evaluation:

```nix
nixosConfigurations.app-template = nixpkgs.lib.nixosSystem {
  inherit system;
  modules = [
    nixos-generators.nixosModules.all-formats
    ./modules/image-base.nix
  ];
};
```

You can then build any format attribute directly:

```bash
nix build .#nixosConfigurations.app-template.config.formats.qcow-efi
```

## Customizing Disk Size, Cloud-Init, and Metadata

Image builders expose format-specific options to control partition sizes and hypervisor integration. For cloud and hypervisor templates, enable `services.cloud-init` so the platform can inject hostnames, network configs, and SSH public keys at first boot:

```nix
# modules/image-base.nix
{ pkgs, ... }:
{
  system.stateVersion = "25.05";

  # Cloud-init handles per-instance hostname, network, and SSH keys on first boot
  services.cloud-init = {
    enable = true;
    network.enable = true;
  };

  services.openssh = {
    enable = true;
    settings.PasswordAuthentication = false;
  };

  # Adjust virtual disk size for QCOW2/raw/Proxmox outputs (in MB)
  virtualisation.diskSize = 8192;

  # Ensure qemu-guest-agent is present for Proxmox/KVM graceful shutdowns
  services.qemuGuest.enable = true;

  environment.systemPackages = with pkgs; [
    curl
    htop
    jq
  ];
}
```

> [!CAUTION]
> Never embed private SSH host keys, API tokens, or `age`/`sops` decryption keys inside an image module. Every file referenced by a NixOS image build is copied into `/nix/store`, which is world-readable and often uploaded to shared binary caches or object storage. Inject instance secrets at runtime via cloud metadata, TPM-sealed credentials, or an external KMS.

## Cross-Building ARM64 Images

Building `aarch64-linux` SD card or cloud images from an `x86_64-linux` workstation requires either a remote `aarch64-linux` builder or `binfmt_misc` QEMU user-mode emulation enabled on the build host:

```nix
# On your x86_64-linux NixOS build machine
{
  boot.binfmt.emulatedSystems = [ "aarch64-linux" ];
}
```

Once enabled, you can build an ARM64 `sd-aarch64` image locally:

```nix
packages.aarch64-linux.rpi-sd = nixos-generators.nixosGenerate {
  system = "aarch64-linux";
  format = "sd-aarch64";
  modules = [ ./modules/rpi-base.nix ];
};
```

```bash
nix build .#packages.aarch64-linux.rpi-sd
```

> [!NOTE]
> `binfmt` emulation is significantly slower than native compilation when packages miss the binary cache. For CI pipelines that regularly produce ARM64 images, configure a native `aarch64-linux` remote builder instead of relying on QEMU emulation.

## Failure Modes

### Disk Space Exhaustion During Image Assembly

Image derivations assemble the full root filesystem inside a temporary QEMU/VM sandbox or disk image file. If `virtualisation.diskSize` is smaller than the closure plus `/boot` EFI system partition, the build fails with `No space left on device` during `nixos-install`.

**Mitigation**: Set `virtualisation.diskSize` explicitly with at least 2–3 GB of headroom above your closure size (or use `virtualisation.diskSize = "auto"` where supported by the format). Also ensure `/tmp` or the Nix build directory on the host has enough free space to hold both the intermediate store paths and the final uncompressed image.

### Cloned Images Sharing Identity or ZFS `hostId`

Booting multiple VMs from a single generated image without first-boot randomization causes collisions in `/etc/machine-id`, SSH host keys, or `networking.hostId` (which breaks ZFS pool imports across nodes).

**Mitigation**: Leave `networking.hostId` unset unless the image itself uses ZFS, let `systemd` generate `/etc/machine-id` on first boot (or ship an empty `/etc/machine-id`), and rely on `sshd` or `cloud-init` to generate unique SSH host keys per instance.

### Stale `system.stateVersion` in Long-Lived Templates

Building a template image on `nixos-25.05` while pinning `system.stateVersion = "22.11"` from an old copy-pasted file preserves legacy defaults for stateful services such as PostgreSQL or OpenSSH.

**Mitigation**: Align `system.stateVersion` in image templates with the `nixpkgs` release branch used to build the image, and bump it intentionally when cutting a new major template generation.
