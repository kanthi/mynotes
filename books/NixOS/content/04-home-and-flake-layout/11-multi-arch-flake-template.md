---
title: A Multi-Arch Flake Template that Stays Boring
---

# A Multi-Arch Flake Template that Stays Boring

Most flakes start on `x86_64-linux` and break the moment an `aarch64-darwin` laptop or an `aarch64-linux` ARM server enters the team. Adding `flake-utils` or complex meta-frameworks can obscure what a flake actually outputs. A boring, zero-dependency multi-arch `flake.nix` uses `nixpkgs.lib.genAttrs` to fan out per-system outputs cleanly while keeping system-agnostic outputs (`overlays`, `nixosModules`, `nixosConfigurations`) at the top level.

![Multi-architecture Nix flake fan-out across x86_64-linux, aarch64-linux, and aarch64-darwin](../../images/diagram-nixos-multiarch-flake.svg)

## The core `forAllSystems` pattern

`nixpkgs.lib.genAttrs` takes a list of system strings and a function `system -> attrset`, returning `{ x86_64-linux = ...; aarch64-linux = ...; aarch64-darwin = ...; }`. Because `nixpkgs` is already an input to every Nix flake, this pattern requires zero extra flake inputs and stays readable years later.

```nix
{
  description = "Boring multi-arch project flake";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
  };

  outputs = { self, nixpkgs }:
    let
      supportedSystems = [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
      ];

      forAllSystems =
        f:
        nixpkgs.lib.genAttrs supportedSystems (
          system:
          f {
            inherit system;
            pkgs = import nixpkgs {
              inherit system;
              overlays = [ self.overlays.default ];
            };
          }
        );
    in
    {
      overlays.default = final: prev: {
        hello-service = final.callPackage ./pkgs/hello-service.nix { };
      };

      packages = forAllSystems ({ pkgs, ... }: {
        default = pkgs.hello-service;
        hello-service = pkgs.hello-service;
      });

      devShells = forAllSystems ({ pkgs, ... }: {
        default = pkgs.mkShell {
          packages = with pkgs; [
            go
            gopls
            golangci-lint
          ];
        };
      });

      formatter = forAllSystems ({ pkgs, ... }: pkgs.nixfmt-rfc-style);

      checks = forAllSystems ({ pkgs, ... }:
        {
          package = pkgs.hello-service;
        }
        // nixpkgs.lib.optionalAttrs pkgs.stdenv.isLinux {
          # NixOS VM tests only run on Linux
          vm-smoke = pkgs.testers.runNixOSTest {
            name = "hello-service-smoke";
            nodes.machine = { ... }: {
              nixpkgs.overlays = [ self.overlays.default ];
              environment.systemPackages = [ pkgs.hello-service ];
            };
            testScript = ''
              machine.succeed("hello-service --version")
            '';
          };
        }
      );
    };
}
```

Every output in this `flake.nix` obeys the standard Nix flake schema:

- **`packages.<system>`**, **`devShells.<system>`**, **`formatter.<system>`**, and **`checks.<system>`** are generated per architecture via `forAllSystems`.
- **`overlays.default`** is system-independent and sits at the top level, applied automatically when `forAllSystems` imports `nixpkgs`.
- **Linux-only checks** are guarded with `nixpkgs.lib.optionalAttrs pkgs.stdenv.isLinux` so `nix flake check` on `aarch64-darwin` does not fail trying to evaluate a Linux kernel or QEMU VM test.

> [!TIP]
> If you do not need custom overlays, you can replace `import nixpkgs { inherit system; }` with `nixpkgs.legacyPackages.${system}` to avoid re-evaluating Nixpkgs from scratch on every flake evaluation.

## Separating per-system outputs from host configurations

When a repository also manages NixOS servers (`x86_64-linux` and `aarch64-linux`), keep `nixosConfigurations` outside `forAllSystems`. A host configuration already binds to a single target architecture via `nixpkgs.hostPlatform` or `system`:

```nix
{
  nixosConfigurations = {
    edge-arm-01 = nixpkgs.lib.nixosSystem {
      system = "aarch64-linux";
      modules = [
        ./hosts/edge-arm-01/configuration.nix
        { nixpkgs.overlays = [ self.overlays.default ]; }
      ];
    };

    core-x86-01 = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        ./hosts/core-x86-01/configuration.nix
        { nixpkgs.overlays = [ self.overlays.default ]; }
      ];
    };
  };
}
```

To verify both hosts in CI without maintaining a separate script, wire each host's `system.build.toplevel` into `checks.<system>` using its own target architecture:

```nix
checks = forAllSystems ({ system, pkgs, ... }:
  {
    package = pkgs.hello-service;
  }
  // nixpkgs.lib.optionalAttrs (system == "aarch64-linux") {
    host-edge-arm-01 = self.nixosConfigurations.edge-arm-01.config.system.build.toplevel;
  }
  // nixpkgs.lib.optionalAttrs (system == "x86_64-linux") {
    host-core-x86-01 = self.nixosConfigurations.core-x86-01.config.system.build.toplevel;
  }
);
```

## Building across architectures from one workstation

Having `aarch64-linux` outputs in `flake.nix` does not automatically let an `x86_64-linux` laptop execute `aarch64-linux` binaries during builds. You have three options for building foreign-architecture derivations:

1. **Native CI matrix**: Run `nix flake check` on native `x86_64-linux`, `aarch64-linux`, and `aarch64-darwin` runners in GitHub Actions or Forgejo Actions. This is the fastest and most reliable option.
2. **Remote builders (`nix.buildMachines`)**: Configure an ARM64 Linux host (or macOS build machine) in `/etc/nix/machines` or NixOS `nix.buildMachines` so `nix build .#packages.aarch64-linux.default` offloads natively over SSH.
3. **QEMU binfmt emulation (Linux hosts only)**: Enable `boot.binfmt.emulatedSystems = [ "aarch64-linux" ];` in your NixOS workstation configuration. Emulation is slow for large C/Rust compiles, but works well for building small scripts, container images, or `nixosConfigurations` closures when most dependencies come from `cache.nixos.org`.

> [!WARNING]
> Do not enable `boot.binfmt.emulatedSystems` on production servers just to build foreign images; keep binfmt emulation on developer workstations or dedicated builder VMs, and prefer native builders for heavy compilation.

## Exposing the template with `nix flake init`

Once you settle on a boring layout, expose it from a central templates repository via `templates.default` so new projects start with identical conventions:

```nix
{
  outputs = { ... }: {
    templates.default = {
      path = ./template;
      description = "Boring multi-arch Nix flake with checks and devShell";
    };
  };
}
```

Any developer can then scaffold a new repository in one command:

```bash
nix flake init -t github:your-org/nix-templates#default
```

## Common failure modes

- **Evaluating `pkgs` with `allowUnfree = true` inconsistently**: If `forAllSystems` sets `config.allowUnfree = true;` in `import nixpkgs`, but `nixosConfigurations` does not, packages that build in `nix build` will fail evaluation inside `nixos-rebuild`. Centralize `nixpkgs` config or pass `nixpkgs.config.allowUnfree = true` explicitly in both places.
- **Linux-only packages leaking into `packages.aarch64-darwin`**: Adding a systemd-only service or `linuxPackages` tool to `packages` unconditionally causes `nix flake check` on macOS to fail evaluation (`package is not available on the requested hostPlatform`). Filter platform-specific packages with `lib.optionalAttrs pkgs.stdenv.isLinux` or set `meta.platforms` accurately on the derivation.
- **Using `builtins.currentSystem` inside a flake**: `builtins.currentSystem` is impure and forbidden in flake evaluation. Always accept `system` as an argument from `forAllSystems` or `pkgs.stdenv.hostPlatform.system`.

## Related chapters

- [Flake layout](01-flake-layout.md) for directory conventions inside a flake repository.
- [Flake parts](07-flake-parts.md) for when a multi-arch flake grows large enough to split across modules.
- [Flake checks](08-flake-checks.md) for structuring CI gates across `checks.<system>`.
