---
title: 'Project 5: Distro identity and branding'
---

# Project 5 — Name your distro: identity, versioning, branding assets

Every Linux distribution exposes its identity through `/etc/os-release`, boot loader menu labels, `/etc/issue`, and desktop metadata. On NixOS, those files are generated declaratively from `system.nixos.*` options rather than edited in place. Packaging your branding assets (logos, wallpapers, MOTD, and `/etc/os-release` metadata) into a dedicated NixOS module and asset derivation ensures every host and installer ISO built from your flake carries a consistent, traceable build identity.

---

## How NixOS generates OS identity

NixOS synthesizes `/etc/os-release`, `nixos-version`, and boot entry titles from the `system.nixos` namespace:

| Option | Target field in `/etc/os-release` / CLI | Example value |
|--------|------------------------------------------|---------------|
| `system.nixos.distroName` | `NAME`, `PRETTY_NAME` | `"AcmeOS"` |
| `system.nixos.distroId` | `ID` (lowercase, no spaces) | `"acmeos"` |
| `system.nixos.codeName` | `VERSION_CODENAME` | `"Granite"` |
| `system.nixos.release` | `VERSION_ID` | `"26.05"` |
| `system.nixos.versionSuffix` | Appended to `VERSION` and `nixos-version` | `".20260501.a1b2c3d"` |
| `system.nixos.revision` | Git revision reported by `nixos-version --json` | `self.shortRev or "dirty"` |
| `system.nixos.label` | Bootloader entry name (`systemd-boot` / GRUB) | `"26.05-acmeos-a1b2c3d"` |
| `system.nixos.variant_id` | `VARIANT_ID` (edition discriminator) | `"workstation"` |

> [!IMPORTANT]
> Keep `system.nixos.distroId` strictly lowercase ASCII (`[a-z0-9._-]`) and consider setting `system.nixos.extraOSReleaseArgs` or leaving `ID_LIKE="nixos"` intact if third-party installers or monitoring agents inspect `/etc/os-release` to detect NixOS.

---

## Packaging branding assets as a derivation

Never reference raw asset paths like `../../assets/logo.png` directly inside multiple NixOS modules without a derivation. Wrapping assets in `stdenvNoCC.mkDerivation` gives them a stable store path, validates their presence at build time, and lets desktop, Plymouth, and greeter modules consume `pkgs.acme-branding` uniformly.

```text
my-distro/
├── flake.nix
├── assets/
│   ├── logo.svg
│   ├── wallpaper.png
│   └── issue.txt
├── pkgs/
│   └── branding-assets.nix
└── modules/
    └── identity.nix
```

```nix
# pkgs/branding-assets.nix
{ lib, stdenvNoCC }:

stdenvNoCC.mkDerivation {
  pname = "acme-branding-assets";
  version = "1.0.0";

  src = lib.cleanSource ../assets;

  dontBuild = true;

  installPhase = ''
    runHook preInstall

    install -Dm644 logo.svg "$out/share/acmeos/logo.svg"
    install -Dm644 wallpaper.png "$out/share/backgrounds/acmeos/default.png"
    install -Dm644 issue.txt "$out/share/acmeos/issue.txt"

    runHook postInstall
  '';

  meta = {
    description = "AcmeOS logos, wallpapers, and console banner assets";
    license = lib.licenses.cc-by-sa-40;
  };
}
```

---

## Versioning from Git flake metadata

Flakes expose `self.rev`, `self.shortRev`, `self.dirtyShortRev`, and `self.lastModifiedDate` without invoking `git` impurily at evaluation time. Wiring these into `system.nixos.*` binds every deployed system generation to the exact commit that built it:

```nix
# modules/identity.nix
{ config, lib, pkgs, self, ... }:

let
  cfg = config.acmeos.identity;
  gitRev = self.shortRev or self.dirtyShortRev or "dev";
  buildDate = builtins.substring 0 8 (self.lastModifiedDate or "19700101");
in
{
  options.acmeos.identity = {
    enable = lib.mkEnableOption "AcmeOS distribution identity and branding";

    variant = lib.mkOption {
      type = lib.types.enum [ "workstation" "server" "installer" ];
      default = "workstation";
      description = "Edition identifier written to /etc/os-release VARIANT_ID.";
    };

    bannerText = lib.mkOption {
      type = lib.types.str;
      default = "AcmeOS (NixOS 26.05) \\n \\l";
      description = "Console login banner written to /etc/issue.";
    };
  };

  config = lib.mkIf cfg.enable {
    system.nixos = {
      distroName = "AcmeOS";
      distroId = "acmeos";
      codeName = "Granite";
      release = "26.05";
      variant_id = cfg.variant;
      revision = gitRev;
      versionSuffix = ".${buildDate}.${gitRev}";
      label = "${config.system.nixos.release}-${cfg.variant}-${gitRev}";
    };

    # Ship branding assets in the system profile
    environment.systemPackages = [ pkgs.acme-branding-assets ];

    # Declarative console login banner (/etc/issue)
    environment.etc."issue".text = ''
      ${cfg.bannerText}
      Build: ${config.system.nixos.label}

    '';

    # Expose a machine-readable build manifest for fleet inventory scripts
    environment.etc."acmeos-release.json".text = builtins.toJSON {
      distro = config.system.nixos.distroName;
      variant = cfg.variant;
      release = config.system.nixos.release;
      revision = gitRev;
      buildDate = buildDate;
    };
  };
}
```

### Wiring the module and overlay in `flake.nix`

```nix
# flake.nix
{
  description = "AcmeOS identity and branding module";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
  };

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
    in
    {
      overlays.branding = final: prev: {
        acme-branding-assets = final.callPackage ./pkgs/branding-assets.nix { };
      };

      nixosModules.identity = ./modules/identity.nix;

      nixosConfigurations.acme-demo = nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs = { inherit self; };
        modules = [
          self.nixosModules.identity
          {
            nixpkgs.overlays = [ self.overlays.branding ];
            acmeos.identity = {
              enable = true;
              variant = "workstation";
            };
            # Minimal stub so nixosSystem evaluates without hardware-configuration.nix
            boot.loader.systemd-boot.enable = true;
            fileSystems."/" = {
              device = "/dev/disk/by-label/nixos";
              fsType = "ext4";
            };
            system.stateVersion = "26.05";
          }
        ];
      };
    };
}
```

---

## Failure modes and diagnostics

1. **Invalid characters in `system.nixos.label`**
   - *Symptom*: `systemd-boot` fails during `nixos-rebuild switch` or writes malformed `.conf` filenames in `/boot/loader/entries/`.
   - *Cause*: `system.nixos.label` contains spaces, slashes, or shell metacharacters.
   - *Fix*: Restrict `label` to `[A-Za-z0-9._-]`. Use `lib.strings.sanitizeDerivationName` if incorporating dynamic branch names.
2. **`self.shortRev` missing on a dirty working tree**
   - *Symptom*: `error: attribute 'shortRev' missing` during local `nixos-rebuild build` when uncommitted edits exist.
   - *Fix*: Always chain `self.shortRev or self.dirtyShortRev or "dev"`. In CI, enforce a clean tree (`git diff --exit-code`) so production artifacts never ship `-dirty` revisions.
3. **Asset path not found in pure flake evaluation**
   - *Symptom*: `error: getting status of '.../assets/logo.svg': No such file or directory`.
   - *Cause*: New files in `assets/` were not staged with `git add`. Flakes copy only Git-tracked files into `/nix/store`.
   - *Fix*: Run `git add assets/` before building.
4. **Overwriting `/etc/issue` conflicts with another module**
   - *Symptom*: `error: The option 'environment.etc.issue.text' has conflicting definition values`.
   - *Fix*: Use `lib.mkForce` only if intentionally overriding a base profile, or set `services.getty.greetingLine` / `services.getty.helpLine` when using the `getty` module.

---

## Verification

Build the system toplevel derivation without switching the host and inspect the generated identity files directly inside `./result`:

```bash
# Build the NixOS system closure
nix build .#nixosConfigurations.acme-demo.config.system.build.toplevel

# Inspect generated /etc/os-release and custom manifest
cat ./result/etc/os-release
cat ./result/etc/acmeos-release.json
cat ./result/etc/issue

# Verify nixos-version reports the Git-derived suffix
./result/sw/bin/nixos-version --json

# Confirm branding assets are present in the system profile
ls -la ./result/sw/share/acmeos/
ls -la ./result/sw/share/backgrounds/acmeos/
```
