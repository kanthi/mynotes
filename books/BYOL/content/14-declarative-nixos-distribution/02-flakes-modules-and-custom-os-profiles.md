# Flakes, Modules, and Custom OS Profiles

Building a custom distribution on top of NixOS means defining a reproducible entry point, composing reusable OS configuration modules, and layering custom packages or kernel patches cleanly over upstream `nixpkgs`. Flakes and the NixOS module system provide both the dependency lockfile and the typed configuration algebra to manage fleets of diverse machines from a single repository.

## Flakes as the Distribution Entry Point

A Nix flake replaces implicit channel state (`nix-channel`) with an explicit `flake.nix` manifest and a cryptographic `flake.lock` file. Every external input—`nixpkgs`, `disko`, `sops-nix`, `lanzaboote`, or your own package repositories—is pinned to an exact Git revision and NAR hash.

```nix
# flake.nix
{
  description = "KestrelOS declarative distribution";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, disko, ... }@inputs:
    let
      supportedSystems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = nixpkgs.lib.genAttrs supportedSystems;
    in
    {
      # Custom distribution overlay
      overlays.default = import ./overlays/default.nix;

      # Reusable NixOS modules exported to downstream consumers
      nixosModules = {
        core = import ./modules/core.nix;
        hardened = import ./modules/hardened.nix;
      };

      # Target machine and appliance definitions
      nixosConfigurations = {
        kestrel-edge = nixpkgs.lib.nixosSystem {
          system = "x86_64-linux";
          specialArgs = { inherit inputs; };
          modules = [
            disko.nixosModules.disko
            self.nixosModules.core
            self.nixosModules.hardened
            ./hosts/kestrel-edge/configuration.nix
          ];
        };
      };

      # Custom packages exposed via `nix build .#<pkg>`
      packages = forAllSystems (system:
        let
          pkgs = import nixpkgs {
            inherit system;
            overlays = [ self.overlays.default ];
          };
        in
        {
          kestrel-cli = pkgs.kestrel-cli;
        }
      );
    };
}
```

> [!IMPORTANT]
> When a flake resides inside a Git repository, Nix only copies **Git-tracked** files into the store for evaluation. Creating a new `.nix` module without running `git add <file>` causes `nix build` or `nixos-rebuild` to fail with `error: getting status of '...': No such file or directory`.

Update locked inputs deterministically and inspect changes before rebuilding:

```bash
# Update a single input without touching others
nix flake lock --update-input nixpkgs

# Inspect flake outputs and verify syntax/evaluation
nix flake check --no-build
```

## The NixOS Module System

Every NixOS module is a function taking `{ config, lib, pkgs, ... }` and returning either a direct attribute set or `{ options = ...; config = ...; imports = ...; }`. Nix evaluates all imported modules simultaneously as a lazy fixed point (`lib.evalModules`), merging lists, uniting attribute sets, and resolving option priorities.

### Typed Options and Priority Resolution

When building custom OS profiles, declare typed options with `lib.mkOption` so invalid types or missing values fail at evaluation time rather than at boot:

```nix
# modules/core.nix
{ config, lib, pkgs, ... }:

let
  cfg = config.kestrel.core;
in
{
  options.kestrel.core = {
    enable = lib.mkEnableOption "KestrelOS baseline configuration";

    telemetryEndpoint = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description = "Optional HTTPS endpoint for host health metrics.";
      example = "https://metrics.kestrel.internal/v1/ingest";
    };

    extraAuthorizedKeys = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      description = "SSH public keys granted administrative access.";
    };
  };

  config = lib.mkIf cfg.enable {
    system.nixos.distroName = "KestrelOS";
    system.nixos.distroId = "kestrel";

    nix.settings = {
      experimental-features = [ "nix-command" "flakes" ];
      auto-optimise-store = true;
      trusted-users = [ "root" "@wheel" ];
    };

    services.openssh = {
      enable = true;
      settings = {
        PasswordAuthentication = false;
        KbdInteractiveAuthentication = false;
        PermitRootLogin = "prohibit-password";
      };
    };

    users.users.admin = {
      isNormalUser = true;
      extraGroups = [ "wheel" ];
      openssh.authorizedKeys.keys = cfg.extraAuthorizedKeys;
    };
  };
}
```

Priority helpers resolve conflicts when multiple modules set the same option:

| Helper | Numeric Priority | Behavior |
| :--- | :--- | :--- |
| `lib.mkForce` | `50` | Overrides normal assignments and `mkDefault` values. |
| Normal assignment | `100` | Default priority; conflicting normal assignments on scalar options raise an error. |
| `lib.mkDefault` | `1000` | Acts as a fallback default that any normal assignment overrides cleanly. |
| `lib.mkOrder` | Configurable | Controls ordering inside lists or multi-line strings (`mkBefore` = 500, `mkAfter` = 1500). |

## Composing Custom OS Profiles

Structure a distribution around composable **roles** or **profiles** rather than duplicating settings across host files. A typical hierarchy separates hardware, baseline OS policy, security hardening, and workload roles:

```text
├── flake.nix
├── overlays/
│   └── default.nix
├── modules/
│   ├── core.nix          # Nix settings, branding, SSH, base packages
│   ├── hardened.nix      # Kernel sysctls, AppArmor, auditd, firewall
│   ├── workstation.nix   # Wayland compositor, PipeWire, fonts
│   └── server.nix        # Unattended upgrades, Prometheus exporters
└── hosts/
    ├── kestrel-edge/
    │   ├── configuration.nix
    │   └── hardware-configuration.nix
    └── kestrel-builder/
        └── configuration.nix
```

A hardened profile layers kernel parameters, strict firewalling, and service sandboxing onto any host that enables it:

```nix
# modules/hardened.nix
{ config, lib, pkgs, ... }:

{
  options.kestrel.hardened.enable = lib.mkEnableOption "KestrelOS security hardening";

  config = lib.mkIf config.kestrel.hardened.enable {
    security.apparmor.enable = true;
    security.sudo.execWheelOnly = true;

    networking.nftables.enable = true;
    networking.firewall.enable = true;

    boot.kernel.sysctl = {
      "kernel.kptr_restrict" = 2;
      "kernel.dmesg_restrict" = 1;
      "kernel.unprivileged_bpf_disabled" = 1;
      "net.ipv4.conf.all.rp_filter" = 1;
      "net.ipv4.tcp_syncookies" = 1;
    };
  };
}
```

## Overlays for Custom Packages and Patches

An overlay is a function `final: prev: { ... }` that transforms `nixpkgs` without forking it. Use `prev` to reference the upstream package being overridden (avoiding infinite recursion) and `final` for runtime dependencies so downstream overrides propagate:

```nix
# overlays/default.nix
final: prev: {
  kestrel-cli = final.callPackage ../pkgs/kestrel-cli { };

  # Apply a custom patch or build flag to an upstream package
  curl = prev.curl.overrideAttrs (old: {
    configureFlags = (old.configureFlags or [ ]) ++ [ "--enable-ares" ];
  });
}
```

Apply the overlay cleanly inside a NixOS configuration via `nixpkgs.overlays = [ self.overlays.default ];`.

### Common Failure Modes

- **Infinite recursion (`infinite recursion encountered`)**: Occurs when `imports` depends on `config` (for example, `imports = lib.optional config.kestrel.hardened.enable ./extra.nix;`), or when an overlay references `final.pkg` instead of `prev.pkg` while defining `pkg`. Keep `imports` unconditional and gate behavior inside `config = lib.mkIf ...`.
- **Conflicting option definitions**: Two modules setting `services.openssh.settings.PermitRootLogin` to different strings without `mkDefault`/`mkForce` will fail evaluation with `The option ... has conflicting definitions`. Use `lib.mkDefault` in shared profiles and reserve unannotated values or `lib.mkForce` for host-specific overrides.
- **Impure evaluation errors**: Reading `/etc/hostname` or using `builtins.currentTime` fails under flake pure evaluation. Pass host identity explicitly via module options or `specialArgs`.
