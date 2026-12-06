# Sample distro branding assets (lab only)

This directory holds reference notes and placeholder layout conventions for customizing NixOS boot splashes, greeters, and `/etc/os-release` identity in lab environments. Keeping branding assets isolated from upstream `nixpkgs` overrides ensures that visual customization remains modular, reproducible, and easy to strip before upstreaming packages.

## Asset Inventory and Licensing

A minimal NixOS branding overlay typically groups four asset classes under a flake-local `branding/` directory:

```text
branding/
├── logo.svg                 # Vector mark used by Plymouth, greeters, and docs
├── splash-1920x1080.png     # Rasterized fallback for framebuffer consoles
├── plymouth/
│   ├── lab-distro.plymouth  # Theme descriptor
│   └── lab-distro.script    # Plymouth animation script
└── os-release.nix           # Declarative distro identity module
```

> [!WARNING]
> Do not commit proprietary fonts, licensed stock imagery, or organization-specific trademarks into public repositories. Use self-authored SVGs and permissive fonts (such as Noto, Inter, or JetBrains Mono from `nixpkgs`) for lab and template repositories.

## Integrating Branding into a Custom NixOS ISO and System

Reference assets relative to the flake root (`./branding/...`) so Nix copies them into `/nix/store` hermetically without relying on ambient host paths:

```nix
# branding/os-release.nix
{ lib, ... }:

{
  system.nixos = {
    distroName = "LabOS";
    distroId = "labos";
    codeName = "anvil";
    vendorName = "Internal Infrastructure Lab";
  };

  # Ensure both live ISOs and installed hosts carry the same identity
  boot.loader.grub.splashImage = lib.mkDefault ./splash-1920x1080.png;
}
```

Because `system.nixos.*` options feed `/etc/os-release`, `systemd-boot` entries, and `nixos-rebuild` generation descriptions, changing them requires no manual file edits under `/etc`.

## Verification

Build a headless or graphical VM from your flake to verify that all referenced asset paths evaluate cleanly and appear in the resulting `/nix/store` closure:

```bash
nix flake check
nixos-rebuild build-vm --flake .#lab-workstation
./result/bin/run-lab-workstation-vm
```

Inspect `/etc/os-release` inside the running VM to confirm `NAME`, `ID`, and `VERSION_CODENAME` match your branding module.
