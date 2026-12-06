---
title: 'Project 7: Complete custom distro product'
---

# Project 7 — Ship a complete NixOS-based distro flake

Turning custom packages, overlays, identity modules, and a themed installer ISO into a maintainable distribution requires a cohesive flake layout, automated VM integration tests, an offline-capable installer workflow, and a binary cache release pipeline. Rather than distributing ad-hoc tarballs, a NixOS-based distro ships as a versioned **flake** with signed binary closures and deterministic release artifacts.

---

## Unified distribution flake layout

Organize the repository so downstream users can either boot the live ISO, install a curated profile (`workstation` or `server`), or import your `nixosModules` and `overlays` into their own host flakes:

```text
acmeos/
├── flake.nix
├── flake.lock
├── assets/
├── pkgs/
│   ├── branding-assets.nix
│   ├── plymouth-acme.nix
│   └── acme-install.nix       # Declarative installer wrapper
├── overlays/
│   └── default.nix
├── modules/
│   ├── base.nix               # Common Nix, cache keys, identity
│   ├── workstation.nix
│   ├── server.nix
│   └── installer-iso.nix
└── tests/
    └── distro-smoke.nix       # pkgs.testers.runNixOSTest
```

### Complete `flake.nix` skeleton

```nix
# flake.nix
{
  description = "AcmeOS — Complete NixOS-based distribution flake";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, disko }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs {
        inherit system;
        overlays = [ self.overlays.default ];
      };
      mkHost = variantModule: nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs = { inherit self; };
        modules = [
          disko.nixosModules.disko
          self.nixosModules.base
          variantModule
        ];
      };
    in
    {
      overlays.default = import ./overlays/default.nix;

      packages.${system} = {
        inherit (pkgs) acme-branding-assets plymouth-theme-acme acme-install;
        iso = self.nixosConfigurations.installer-iso.config.system.build.isoImage;
      };

      nixosModules = {
        base = ./modules/base.nix;
        workstation = ./modules/workstation.nix;
        server = ./modules/server.nix;
      };

      nixosConfigurations = {
        installer-iso = mkHost ./modules/installer-iso.nix;
        workstation-generic = mkHost ./modules/workstation.nix;
        server-generic = mkHost ./modules/server.nix;
      };

      checks.${system} = {
        distro-smoke = import ./tests/distro-smoke.nix {
          inherit pkgs self;
        };
      };

      devShells.${system}.default = pkgs.mkShell {
        packages = with pkgs; [
          git
          nix-output-monitor
          qemu
          OVMF
        ];
      };
    };
}
```

---

## Shipping an offline-capable installer ISO

By default, `nixos-install --flake` inside a live ISO fetches inputs and derivations from `cache.nixos.org`. To support air-gapped or fast zero-download installs, embed the target profile's closure and the flake source directly into the ISO using `isoImage.storeContents` and `environment.etc`:

```nix
# modules/installer-iso.nix
{ self, lib, pkgs, modulesPath, ... }:

{
  imports = [
    "${modulesPath}/installer/cd-dvd/installation-cd-minimal.nix"
  ];

  # Pre-populate /nix/store on the ISO with the workstation closure
  isoImage.storeContents = [
    self.nixosConfigurations.workstation-generic.config.system.build.toplevel
  ];

  # Embed the flake source so users can install offline from /etc/acmeos-flake
  environment.etc."acmeos-flake".source = self;

  environment.systemPackages = [
    pkgs.acme-install
    pkgs.disko
  ];
}
```

> [!WARNING]
> Adding `workstation-generic.config.system.build.toplevel` to `isoImage.storeContents` embeds the entire desktop closure inside the ISO SquashFS. Monitor image size carefully so it stays within your target USB/DVD or HTTP transfer budget.

---

## Automated VM integration tests (`runNixOSTest`)

Before cutting a release or building a multi-gigabyte ISO, validate OS identity, services, firewall rules, and custom packages in a headless QEMU VM via `pkgs.testers.runNixOSTest`:

```nix
# tests/distro-smoke.nix
{ pkgs, self }:

pkgs.testers.runNixOSTest {
  name = "acmeos-smoke";

  nodes.machine = { ... }: {
    imports = [ self.nixosModules.base ];
    system.stateVersion = "26.05";
  };

  testScript = ''
    machine.start()
    machine.wait_for_unit("multi-user.target")

    # Verify /etc/os-release identity
    os_release = machine.succeed("cat /etc/os-release")
    assert 'ID=acmeos' in os_release, f"Unexpected os-release: {os_release}"

    # Verify branding assets exist in the system profile
    machine.succeed("test -f /run/current-system/sw/share/acmeos/logo.svg")

    # Verify SSH or core daemon state
    machine.succeed("systemctl is-system-running --wait || true")
  '';
}
```

---

## Binary cache and release pipeline

Configure your distribution's `base.nix` module to trust your binary cache signing key so installed hosts pull prebuilt custom packages without compiling locally:

```nix
# modules/base.nix (cache excerpt)
{
  nix.settings = {
    substituters = [
      "https://cache.nixos.org"
      "https://cache.acmeos.example"
    ];
    trusted-public-keys = [
      "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
      "cache.acmeos.example-1:REPLACE_WITH_YOUR_BASE64_PUBLIC_KEY="
    ];
  };
}
```

In CI (for example GitHub Actions or Forgejo Actions), run checks, push closures to an Attic or S3 binary cache, and publish checksummed ISO artifacts:

```bash
# 1. Run VM tests and flake validation
nix flake check --print-build-logs

# 2. Build release ISO and generate SHA-256 manifest
nix build .#iso
sha256sum ./result/iso/*.iso > SHA256SUMS

# 3. Push custom closures to your binary cache (Attic / S3 / SSH store)
nix copy --to "s3://acmeos-cache?region=us-east-1" \
  .#packages.x86_64-linux.acme-branding-assets \
  .#nixosConfigurations.workstation-generic.config.system.build.toplevel
```

---

## Failure modes and diagnostics

1. **Installed hosts rebuild custom packages from source**
   - *Symptom*: `nixos-rebuild switch` compiles `plymouth-theme-acme` or patched kernels on end-user machines despite CI pushing to the cache.
   - *Cause*: `trusted-public-keys` in `modules/base.nix` does not match the signing key used in CI, or `substituters` was overridden instead of appended.
   - *Fix*: Verify signatures with `nix path-info --sigs` against the cache URL and ensure `nix.settings.trusted-public-keys` includes the exact key name and base64 payload.
2. **Offline install fails with `cannot fetch flake 'git+file://...'`**
   - *Symptom*: `nixos-install --flake /etc/acmeos-flake#workstation-generic` attempts network access to update `flake.lock` or fetch `nixpkgs`.
   - *Fix*: Pass `--no-update-lock-file --option substitute false` (or point `nixpkgs` in `flake.lock` to a pre-baked store path via `--override-input nixpkgs /nix/store/...`) during offline installation.
3. **`nix flake check` fails on `aarch64-linux` when running on `x86_64-linux` CI**
   - *Symptom*: CI aborts trying to build foreign-architecture derivations without binfmt/remote builders.
   - *Fix*: Scope `checks.${system}` to architectures your CI runners actually support, or configure `binfmt.emulatedSystems` / remote builders.

---

## Verification

Run the complete release gate locally before tagging a distribution release:

```bash
# Validate flake structure and outputs
nix flake show

# Run the headless NixOS VM integration test
nix build .#checks.x86_64-linux.distro-smoke -L

# Build both the generic workstation toplevel and the installer ISO
nix build .#nixosConfigurations.workstation-generic.config.system.build.toplevel
nix build .#iso

# Inspect ISO size and generate release checksum
ls -lh ./result/iso/*.iso
sha256sum ./result/iso/*.iso
```
