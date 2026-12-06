---
title: Specialisations
---

# Specialisations

A NixOS host often needs mutually exclusive system configurations that cannot be toggled by a single user-space command: booting with a discrete GPU bound to `vfio-pci` versus the host driver, running a hardened travel profile with restricted interfaces, or testing a new kernel alongside a known-good baseline. **Specialisations** (`specialisation.<name>`) solve this by building multiple complete NixOS system closures from a single host evaluation and linking them into both the bootloader menu and the runtime system profile.

Unlike separate flake outputs (`nixosConfigurations.laptop-vfio`), specialisations share the base system's evaluation context, rebuild in a single `nixos-rebuild` invocation, and appear as sub-entries under the active generation.

## How `specialisation.<name>` Evaluates and Builds

Each entry under `specialisation.<name>` evaluates a child NixOS module tree and outputs a full system derivation at `/nix/var/nix/profiles/system/specialisation/<name>` (and at `/run/current-system/specialisation/<name>` when the base system is active).

```nix
{ lib, pkgs, ... }:
{
  specialisation = {
    vfio-passthrough.configuration = {
      system.nixos.tags = [ "vfio" ];
      boot.kernelParams = [ "intel_iommu=on" "iommu=pt" "vfio-pci.ids=10de:2684,10de:22ba" ];
      boot.blacklistedKernelModules = [ "nvidia" "nvidia_uvm" "nvidia_modeset" "nvidia_drm" ];
      virtualisation.libvirtd.enable = true;
    };

    low-power.configuration = {
      system.nixos.tags = [ "low-power" ];
      powerManagement.cpuFreqGovernor = lib.mkForce "powersave";
      services.xserver.enable = lib.mkForce false;
    };
  };
}
```

By default, `specialisation.<name>.inheritParentConfig` is `true`: the child configuration imports the entire parent configuration and merges `specialisation.<name>.configuration` on top using standard NixOS module priorities. Setting `inheritParentConfig = false` creates a standalone child configuration from scratch, which requires re-declaring filesystems, bootloaders, and users.

> [!NOTE]
> `system.nixos.tags` appends a short label to the bootloader entry title and `/etc/os-release` `VARIANT_ID`. Without it, distinguishing specialisations in `systemd-boot` or GRUB relies solely on the generated entry filename.

### Module Priority and Overriding the Base System

Because `inheritParentConfig = true` merges the specialisation's module with the base modules at normal priority (`100`), setting an option in the base system without `lib.mkDefault` and setting a conflicting scalar value in the specialisation triggers a module-system conflict error:

```text
error: The option `powerManagement.cpuFreqGovernor' has conflicting definition values:
- In `/etc/nixos/configuration.nix': "performance"
- In `/etc/nixos/specialisations.nix': "powersave"
```

Use `lib.mkForce` inside `specialisation.<name>.configuration` when overriding concrete values from the base configuration, or mark the base configuration's defaults with `lib.mkDefault`. For list-valued options such as `boot.kernelParams` or `networking.interfaces`, values from the base system and the specialisation are **concatenated** rather than replaced unless you wrap the specialisation list in `lib.mkForce`.

### Avoiding Infinite Recursion

A specialisation cannot conditionally read its own merged `config` to decide whether to enable itself, nor can the base configuration inspect `config.specialisation.<name>.configuration` to alter the base system without risking infinite recursion.

To guard base-only settings from bleeding into a specialisation, use `lib.mkIf (config.specialisation != { })` or define a custom option in the base module that specialisations override with `lib.mkForce`:

```nix
{ lib, config, ... }:
{
  options.hostProfile.enableGpu = lib.mkOption {
    type = lib.types.bool;
    default = true;
  };

  config = {
    hardware.nvidia.modesetting.enable = lib.mkIf config.hostProfile.enableGpu true;

    specialisation.headless.configuration = {
      hostProfile.enableGpu = lib.mkForce false;
      system.nixos.tags = [ "headless" ];
    };
  };
}
```

## Boot-Time vs. Runtime Switching

Specialisations support both reboot-based selection and live runtime switching, depending on whether the changes touch kernel parameters, initrd modules, or strictly user-space units.

### Bootloader Integration

When `nixos-rebuild switch` or `nixos-rebuild boot` runs, the bootloader installer (`systemd-boot-builder.py` or GRUB's `install-grub.pl`) inspects `/nix/var/nix/profiles/system-*-link/specialisation/` and emits a boot entry for each specialisation alongside every retained generation.

- **Same kernel and initrd:** If the specialisation only changes user-space services or `/etc` files, `systemd-boot` reuses the base generation's kernel and initrd files on the EFI System Partition (ESP) and only adds a small `.conf` entry under `/boot/loader/entries/`.
- **Different kernel, `boot.kernelParams`, or initrd:** If the specialisation alters `boot.kernelPackages`, `boot.initrd`, or kernel modules, Nix builds a distinct kernel/initrd pair and copies it to `/boot/EFI/nixos/`, increasing ESP consumption per generation.

### Switching at Runtime

When a specialisation does not require rebooting into a different kernel or initrd, switch into it live with `switch-to-configuration`:

```bash
sudo /run/current-system/specialisation/low-power/bin/switch-to-configuration switch
```

Use `test` instead of `switch` if you want the specialisation active only until the next reboot without updating `/nix/var/nix/profiles/system` or bootloader defaults.

> [!WARNING]
> Once you run `/run/current-system/specialisation/low-power/bin/switch-to-configuration switch`, `/run/current-system` points to the `low-power` closure—which does **not** contain a `specialisation/` subdirectory (NixOS clears `specialisation` inside child closures to prevent recursive nesting).

To switch back to the base system at runtime without rebooting, invoke `switch-to-configuration` from `/run/booted-system` (if you booted into the base system) or directly from the active system profile:

```bash
# Return to the base system booted at startup
sudo /run/booted-system/bin/switch-to-configuration switch

# Or switch to a sibling specialisation via the booted base system
sudo /run/booted-system/specialisation/vfio-passthrough/bin/switch-to-configuration switch
```

See [Activation, Reload, Restart, and Deprecation](12-activation-reload-restart-deprecation.md) for how `switch-to-configuration` stops, starts, and reloads systemd units during a live switch.

## Production Patterns

### Travel and Airgapped Hardening

Laptops and field gateways benefit from a hardened specialisation that disables wireless radios, enables stricter firewall rules, and swaps DNS resolvers without maintaining a separate host definition:

```nix
{ lib, ... }:
{
  specialisation.travel-hardened.configuration = {
    system.nixos.tags = [ "hardened" ];
    networking.firewall.allowedTCPPorts = lib.mkForce [ ];
    networking.firewall.allowedUDPPorts = lib.mkForce [ ];
    hardware.bluetooth.enable = lib.mkForce false;
    services.openssh.enable = lib.mkForce false;
    services.avahi.enable = lib.mkForce false;
  };
}
```

### Kernel and Compositor Regression Testing

When upgrading a desktop workstation or bare-metal server to a newer kernel series or Wayland compositor, keep the stable configuration as the base system and place the candidate stack in a specialisation:

```nix
{ pkgs, ... }:
{
  specialisation.kernel-latest.configuration = {
    system.nixos.tags = [ "latest-kernel" ];
    boot.kernelPackages = pkgs.linuxPackages_latest;
  };
}
```

If the candidate kernel fails to boot or panics under load, rebooting and choosing the default generation entry restores the stable kernel immediately.

## Failure Modes and Diagnostics

| Symptom | Root Cause | Fix |
| :--- | :--- | :--- |
| `/run/current-system/specialisation` missing | Already switched into a specialisation at runtime | Use `/run/booted-system/specialisation/<name>` or `/nix/var/nix/profiles/system/specialisation/<name>` |
| `conflicting definition values` on eval | Base option set without `lib.mkDefault` | Wrap the override in `lib.mkForce` inside `specialisation.<name>.configuration` |
| `/boot` runs out of space unexpectedly | Specialisations with unique initrds multiply ESP usage | Cap `boot.loader.systemd-boot.configurationLimit` and share kernel/initrd where possible |
| `vfio-pci` fails to bind GPU on live switch | GPU already bound to host driver at boot | Reboot into the `vfio-passthrough` boot entry instead of switching at runtime |
| Missing filesystems in child system | `inheritParentConfig = false` used without importing hardware config | Keep `inheritParentConfig = true` or explicitly import `hardware-configuration.nix` |

To verify which specialisations exist in the current system profile and inspect their store paths:

```bash
ls -la /nix/var/nix/profiles/system/specialisation/
```

For bootloader entry layout and generation management, see [Rebuild and Generations](03-rebuild-and-generations.md) and [Boot and Hardware](10-boot-and-hardware.md).

Additional references: [NixOS Wiki: Specialisation](https://wiki.nixos.org/wiki/Specialisation).
