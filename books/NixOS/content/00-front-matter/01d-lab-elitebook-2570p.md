---
title: Lab 0C — HP Elitebook 2570p (16 GB) profile
---
# Lab 0C — HP Elitebook 2570p · 16 GB RAM lab profile

Older enterprise laptops such as the HP EliteBook 2570p (3rd-gen Intel Ivy Bridge dual-core/quad-thread, 16 GB DDR3, Intel HD 4000, SATA SSD) make reliable, quiet NixOS lab nodes when configured for memory bounds, early-UEFI firmware quirks, and remote build offloading.

## Hardware baseline and constraints

| Component | Specification | NixOS operational impact |
| :--- | :--- | :--- |
| CPU | Intel Core i5/i7 (Ivy Bridge, 2c/4t) | Needs `hardware.cpu.intel.updateMicrocode = true`; avoid heavy local Rust/C++ compiles |
| Memory | 16 GB DDR3-1600 | Sufficient for evaluation and daily use; requires `zramSwap` for parallel link steps |
| GPU | Intel HD Graphics 4000 | Native `i915` kernel driver; Wayland/X11 works out of the box without proprietary blobs |
| Firmware | Early HP UEFI (2012–2013) | Often ignores custom NVRAM EFI boot entries and falls back to `\EFI\BOOT\BOOTX64.EFI` |
| Networking | Intel 82579LM GbE + Centrino Wi-Fi | Reliable `e1000e` wired NIC; `iwlwifi` benefits from disabling aggressive power-saving |

## Early-UEFI bootloader configuration

Many Ivy Bridge-era HP laptops reset or ignore custom UEFI NVRAM boot entries across firmware updates or battery disconnects. Configure `systemd-boot` with `efiInstallAsRemovable` (or GRUB with `efiInstallAsRemovable = true`) so the bootloader is written to the fallback path `\EFI\BOOT\BOOTX64.EFI`:

```nix
{ ... }:
{
  boot.loader.systemd-boot = {
    enable = true;
    configurationLimit = 8; # Prevent /boot exhaustion on 512 MB ESP
    editor = false;
  };

  boot.loader.efi = {
    canTouchEfiVariables = false;
    efiSysMountPoint = "/boot";
  };
}
```

> [!NOTE]
> If `boot.loader.efi.canTouchEfiVariables = false` is set with `systemd-boot`, verify that `/boot/EFI/BOOT/BOOTX64.EFI` exists after `nixos-rebuild boot`, or use `boot.loader.grub.efiInstallAsRemovable = true` if the firmware refuses to boot `systemd-boot` without an NVRAM entry.

## Memory, swap, and thermal tuning

Evaluating large flakes or compiling packages in 16 GB RAM without swap triggers OOM kills during linker (`ld`/`lld`) spikes. Pair compressed `zramSwap` with `earlyoom` and bounded Nix parallelism:

```nix
{ ... }:
{
  zramSwap = {
    enable = true;
    algorithm = "zstd";
    memoryPercent = 50;
  };

  services.earlyoom = {
    enable = true;
    freeMemThreshold = 5;
    freeSwapThreshold = 10;
  };

  services.thermald.enable = true;

  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    auto-optimise-store = true;
    max-jobs = 2; # Cap concurrent derivations to avoid RAM saturation
    cores = 2;    # Leave headroom for desktop/SSH responsiveness
  };
}
```

## Offloading builds to a remote builder

Use the 2570p as the evaluation and control node while delegating heavy compilation to a desktop, home server, or `nix-dev` VM over SSH:

```nix
{ ... }:
{
  nix.distributedBuilds = true;
  nix.extraOptions = ''
    builders-use-substitutes = true
  '';

  nix.buildMachines = [
    {
      hostName = "nix-dev"; # Configured in /root/.ssh/config or SSH alias
      system = "x86_64-linux";
      protocol = "ssh-ng";
      maxJobs = 8;
      speedFactor = 4;
      supportedFeatures = [ "nixos-test" "benchmark" "big-parallel" "kvm" ];
      sshUser = "nix-builder";
      sshKey = "/root/.ssh/id_ed25519_builder";
    }
  ];
}
```

Test remote build connectivity before relying on it for a full rebuild:

```bash
sudo nix store ping --store ssh-ng://nix-builder@nix-dev
```

## Storage and `/boot` hygiene

On a single SATA SSD (120–500 GB), enable periodic TRIM and aggressive generation pruning:

```nix
{ ... }:
{
  services.fstrim.enable = true;

  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 7d";
  };
}
```

## Failure-mode analysis

| Failure mode | Cause | Fix |
| :--- | :--- | :--- |
| Laptop boots to "BootDevice Not Found (3F0)" | HP UEFI dropped custom NVRAM boot entry | Boot live USB, mount ESP, and install fallback `\EFI\BOOT\BOOTX64.EFI` via `grub-install --removable` or `bootctl --no-variables` |
| System freezes during `nix build` of Rust/C++ crate | `max-jobs = auto` spawns 4 parallel linkers exhausting 16 GB RAM | Set `nix.settings.max-jobs = 2`, enable `zramSwap`, or offload to `nix.buildMachines` |
| Centrino Wi-Fi drops under sustained `nix copy` | `iwlwifi` aggressive power management or 11n AMPDU stalls | Add `boot.extraModprobeConfig = "options iwlwifi power_save=0";` or prefer wired `e1000e` for large store transfers |
| Fan runs continuously at 100% during builds | Ivy Bridge 35W TDP saturates small chassis heatsink | Enable `services.thermald.enable = true` and offload builds to remote builder |
