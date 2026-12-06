---
title: flake-parts (optional structure)
---

# flake-parts (optional structure)

As a flake grows beyond a single `devShell` to include multiple hosts, custom packages, `checks`, formatters, and reusable NixOS modules, a raw `flake.nix` accumulates nested `let ... in` blocks and repeated `forAllSystems` helpers. `flake-parts` (`hercules-ci/flake-parts`) applies the NixOS module system (`lib.evalModules`) to flake outputs, letting you split `perSystem` outputs and top-level `flake` outputs across clean, typed module files.

## When to Use `flake-parts` vs. Plain `flake.nix`

`flake-parts` is optional. Evaluate the trade-offs before adopting it:

| Criteria | Plain `flake.nix` | `flake-parts` |
|---|---|---|
| Small single-host or single-`devShell` repo | Simpler, zero extra inputs | Unnecessary boilerplate |
| Multi-module repo (`packages`, `devShells`, `checks`, `nixosConfigurations`) | Requires manual `forAllSystems` and custom glue | Clean file splitting via `imports = [ ... ]` |
| Ecosystem integrations (`treefmt-nix`, `git-hooks-nix`, `devshell`) | Manual wiring per system | Drop-in `flakeModule` imports |
| Error messages on typos | Raw attrset evaluation errors | Module-system option type checking |

## Anatomy of a `flake-parts` Flake

`flake-parts` separates outputs into two scopes:

1. **`perSystem`**: evaluated once per architecture listed in `systems`. Receives `{ config, self', inputs', pkgs, system, ... }`, and automatically maps `packages`, `devShells`, `checks`, `apps`, and `formatter` into `<output>.<system>.<name>`.
2. **`flake`**: evaluated once at the top level for system-independent outputs (`nixosConfigurations`, `nixosModules`, `overlays`, `templates`).

```nix
# flake.nix
{
  description = "Structured multi-output flake using flake-parts";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    flake-parts.url = "github:hercules-ci/flake-parts";
  };

  outputs = inputs@{ flake-parts, ... }:
    flake-parts.lib.mkFlake { inherit inputs; } {
      systems = [
        "x86_64-linux"
        "aarch64-linux"
      ];

      imports = [
        ./nix/shells.nix
        ./nix/checks.nix
        ./nix/hosts.nix
      ];
    };
}
```

## Splitting Outputs into Module Files

Each imported file is a standard NixOS-style module. Inside `perSystem`, `self'` and `inputs'` are pre-indexed to the current `system`, eliminating repetitive `${system}` lookups (`inputs.foo.packages.${system}.bar` becomes `inputs'.foo.packages.bar`):

```nix
# nix/shells.nix
{ ... }:
{
  perSystem = { pkgs, self', ... }: {
    packages.hello-tool = pkgs.writeShellApplication {
      name = "hello-tool";
      runtimeInputs = [ pkgs.jq ];
      text = ''jq -n '{status: "ok"}' '';
    };

    devShells.default = pkgs.mkShellNoCC {
      packages = [
        self'.packages.hello-tool
        pkgs.nixfmt-rfc-style
        pkgs.nil
      ];
    };
  };
}
```

Top-level `flake` outputs live in their own module file and access `inputs` and `self` via module arguments:

```nix
# nix/hosts.nix
{ inputs, ... }:
{
  flake.nixosConfigurations.workstation = inputs.nixpkgs.lib.nixosSystem {
    system = "x86_64-linux";
    specialArgs = { inherit inputs; };
    modules = [
      ../hosts/workstation/default.nix
    ];
  };
}
```

## Customizing `pkgs` and Overlays in `perSystem`

By default, `flake-parts` instantiates `pkgs` from `inputs.nixpkgs` with default settings. When you need `allowUnfree = true` or custom overlays across all `perSystem` modules, override `_module.args.pkgs` once inside `perSystem`:

```nix
# nix/pkgs.nix
{ inputs, ... }:
{
  perSystem = { system, ... }: {
    _module.args.pkgs = import inputs.nixpkgs {
      inherit system;
      config.allowUnfree = true;
      overlays = [
        inputs.self.overlays.default
      ];
    };
  };
}
```

> [!CAUTION]
> Never access `pkgs` in the same module's `perSystem` argument list if that module defines `_module.args.pkgs` using `pkgs`, or you will trigger infinite recursion. Keep `_module.args.pkgs` in a dedicated `nix/pkgs.nix` module that takes `{ system, ... }` only.

## Integrating Community `flakeModule`s (`treefmt-nix`)

A major advantage of `flake-parts` is composing third-party `flakeModule`s such as `treefmt-nix`, which wires both `nix fmt` (`formatter.<system>`) and `nix flake check` (`checks.<system>.formatting`) from one declaration:

```nix
# nix/checks.nix
{ inputs, ... }:
{
  imports = [
    inputs.treefmt-nix.flakeModule
  ];

  perSystem = { pkgs, ... }: {
    treefmt = {
      projectRootFile = "flake.nix";
      programs.nixfmt.enable = true;
      programs.statix.enable = true;
      programs.shfmt.enable = true;
    };

    checks.smoke-test = pkgs.runCommand "smoke-test" { } ''
      echo "running check" > "$out"
    '';
  };
}
```

Verify the resulting flake layout with:

```bash
nix flake show
nix fmt -- --ci
nix flake check
```

See [Flake checks](08-flake-checks.md) for configuring CI gates and [Overlays (light introduction)](09-overlays-light.md) for structuring shared package overrides.

## Common Failure Modes

| Symptom | Root Cause | Resolution |
|---|---|---|
| `error: infinite recursion encountered` in `perSystem` | `_module.args.pkgs` references `pkgs` or `config` circularly | Isolate `_module.args.pkgs` in its own module taking only `{ system, ... }` |
| `attribute 'x86_64-darwin' missing` | Target architecture omitted from `systems = [ ... ];` | Add the required system string to `systems` in `flake.nix` |
| `error: The option 'nixosConfigurations' does not exist` | Placed `nixosConfigurations` at module top level instead of under `flake.` | Nest system-agnostic outputs under `flake.nixosConfigurations` |
| `inputs'.foo.packages.default` fails | Used `inputs'` outside `perSystem` (in `flake.*`) | Use `inputs'` only inside `perSystem`; use `inputs.foo.packages.${system}` at top level |
| `error: file '.../nix/shells.nix' does not exist` | New module file not staged in Git | Run `git add nix/` before evaluating the flake |

Additional references: [flake-parts documentation](https://flake.parts/).
