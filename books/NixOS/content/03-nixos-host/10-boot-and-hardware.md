---
title: Boot and hardware
---
# Boot and hardware

NixOS treats the bootloader, initrd, kernel, firmware, and device drivers as declarative build outputs of `system.build.toplevel`. Every generation installs its own kernel, initrd, and boot entry so you can roll back to a previous working kernel at the boot menu if a driver or kernel update regresses.

## UEFI and BIOS bootloaders

On modern UEFI systems, `systemd-boot` is the standard NixOS bootloader because it reads kernels and initrds directly from the EFI System Partition (ESP) with minimal configuration and clean generation management:

```nix
{
  boot.loader.systemd-boot = {
    enable = true;
    configurationLimit = 10;
    editor = false; # Disable kernel command-line editing at boot for physical security
  };

  boot.loader.efi = {
    canTouchEfiVariables = true;
    efiSysMountPoint = "/boot";
  };
}
```

Setting `configurationLimit` prevents old kernels and initrds from filling a small ESP; see [Boot partition full](19-boot-partition-full.md) for diagnosing and sizing `/boot`.

### Automatic boot counting (NixOS 26.11+)

With `boot.loader.systemd-boot.bootCounting` enabled in [NixOS 26.11](https://www.fosslinux.com/165035/nixos-26-11-zokor.htm), `systemd-boot` counts failed boot attempts before automatically moving to a generation that worked:

```nix
{
  boot.loader.systemd-boot = {
    enable = true;
    bootCounting = {
      enable = true;
      tries = 3; # Default: 3 attempts before falling back
    };
  };
}
```

New entries receive a boot counter suffix (`nixos-<content-hash>+3.conf`), `systemd-boot` decrements it on every boot attempt, and `systemd-bless-boot.service` removes the counter once `boot-complete.target` is reached. If all attempts fail, `systemd-boot` skips the broken generation and boots the latest known-good one. See [Automatic boot counting with systemd-boot](10b-systemd-boot-boot-counting.md) for health-gate wiring, `bootctl` diagnostics, and filename migration details.

For legacy BIOS hosts, dual-boot setups where Windows or another OS lives on a separate disk without sharing an ESP, or encrypted `/boot`, use GRUB:

```nix
{
  boot.loader.grub = {
    enable = true;
    device = "/dev/disk/by-id/nvme-Samsung_SSD_990_PRO_2TB_...";
    efiSupport = true; # Omit on pure BIOS hosts
    configurationLimit = 10;
  };
}
```

### Secure Boot with Lanzaboote

NixOS does not sign `systemd-boot` entries out of the box. For production laptops, edge nodes, and fleets requiring UEFI Secure Boot, use `lanzaboote`, which replaces `boot.loader.systemd-boot.enable` with a signed UKI (Unified Kernel Image) pipeline:

```nix
{ lib, ... }:

{
  boot.loader.systemd-boot.enable = lib.mkForce false;
  boot.lanzaboote = {
    enable = true;
    pkiBundle = "/var/lib/sbctl";
  };
}
```

## Systemd stage-1 initrd

New NixOS hosts should enable systemd in stage-1 initrd rather than the legacy scripted shell initrd. Systemd stage-1 supports parallel device probing, native `systemd-cryptsetup` for LUKS2/TPM2/FIDO2, and `systemd-networkd` in early boot:

```nix
{
  boot.initrd.systemd.enable = true;
}
```

See [Systemd in stage 1](16-systemd-stage-1.md) for debugging stage-1 units and emergency shells.

## Kernel selection, parameters, and sysctl

By default, NixOS tracks the current LTS kernel (`pkgs.linuxPackages`). Pin a newer kernel when supporting recent hardware (such as Wi-Fi 7, RDNA GPUs, or new NICs), or pin an explicit LTS branch for fleet stability:

```nix
{ pkgs, ... }:

{
  boot.kernelPackages = pkgs.linuxPackages_latest; # Or pkgs.linuxPackages_6_12

  boot.kernelParams = [
    "quiet"
    "udev.log_level=3"
    "iommu=pt"
  ];

  boot.kernel.sysctl = {
    "kernel.sysrq" = 1;
    "net.core.default_qdisc" = "fq";
    "net.ipv4.tcp_congestion_control" = "bbr";
  };
}
```

If an out-of-tree module (such as `zfs`, `v4l2loopback`, or `nvidia`) lags behind the latest kernel, `nix build` fails at build time rather than leaving you with a broken DKMS module at boot.

## Hardware discovery, firmware, and microcode

`nixos-generate-config` inspects the running host and writes `hardware-configuration.nix` with detected storage controllers, filesystems, and CPU vendor settings. In 2025–2026 workflows, `nixos-facter` (`facter.json`) complements this by capturing structured hardware capabilities (PCI devices, TPM, EFI, CPU flags) for reproducible fleet definitions.

A minimal bare-metal hardware profile enables redistributable firmware and CPU microcode updates:

```nix
{ config, lib, ... }:

{
  boot.initrd.availableKernelModules = [
    "nvme"
    "xhci_pci"
    "ahci"
    "usb_storage"
    "sd_mod"
  ];
  boot.kernelModules = [ "kvm-amd" ]; # Or "kvm-intel"

  hardware.enableRedistributableFirmware = true;
  hardware.cpu.amd.updateMicrocode = lib.mkDefault config.hardware.enableRedistributableFirmware;
  # hardware.cpu.intel.updateMicrocode = lib.mkDefault config.hardware.enableRedistributableFirmware;
}
```

> [!IMPORTANT]
> Never ignore `boot.initrd.availableKernelModules`. If you migrate a NixOS configuration from a VM (`virtio_pci`, `virtio_blk`) to bare metal (`nvme`, `ahci`, `megaraid_sas`) without updating `availableKernelModules`, stage-1 initrd cannot see the root block device and drops to an emergency shell.

## Common failure modes

- **`efibootmgr` failures during `nixos-rebuild switch`**: Occurs in VMs without NVRAM persistence, chroot installs without `/sys/firmware/efi/efivars` mounted, or buggy UEFI firmware. Set `boot.loader.efi.canTouchEfiVariables = false;` and install GRUB with `--removable` (or `systemd-boot` to the fallback `\EFI\BOOT\BOOTX64.EFI` path) when NVRAM writes are blocked.
- **Unbootable generation after kernel upgrade with out-of-tree modules**: Select the previous generation in the `systemd-boot` or GRUB menu, boot into it, and run `nixos-rebuild switch --rollback` or pin `boot.kernelPackages` to a compatible LTS branch.
- **Missing firmware blobs**: Wi-Fi adapters, GPUs, and NVMe/NIC cards may fail to initialize silently if `hardware.enableRedistributableFirmware = true;` is omitted. Check `dmesg | grep -i firmware` after boot.

## Build disposable VMs while developing a host configuration

A NixOS VM built from a configuration can provide a fast feedback loop for module and service changes before touching a physical machine. It is especially useful for checking systemd units, network services, and boot behavior; it does not reproduce every hardware, firmware, or device-passthrough condition. Keep test VMs disposable and use a NixOS VM integration test when the behavior must be asserted automatically. Reference: [quick NixOS VMs for development](https://galowicz.de/2023/03/13/quick-vms-with-nixos/).

## Look for narrowly scoped hardware and boot options

NixOS includes focused options that can simplify common host tasks: an `iwd` backend for NetworkManager, zram swap, scheduled SSD discard, binary-format emulation for selected foreign architectures, and systemd-backed initrd behavior for more complex early-boot needs. These can remove local scripts, but the right choice depends on hardware, power-loss behavior, and kernel support. Check the option documentation in the exact nixpkgs revision pinned by the host before enabling it. A curated exploration is [NixOS configuration options worth discovering](https://kokada.capivaras.dev/blog/an-unordered-list-of-hidden-gems-inside-nixos/).
