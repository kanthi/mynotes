---
title: Module system in depth
---

# Module system in depth

Every NixOS host, Home Manager profile, and `flake-parts` configuration is evaluated by `lib.evalModules`. Unlike simple attribute-set merging (`//` or `lib.recursiveUpdate`), the NixOS module system solves a **lazy fixed-point equation** over typed options and conditional definitions, allowing modules to read the final merged `config` while simultaneously contributing values to it.

Understanding the four evaluation phases—and where laziness breaks—prevents infinite recursion and quadratic evaluation bottlenecks in large configurations.

## The four phases of `lib.evalModules`

When you call `lib.evalModules { modules = [ ... ]; specialArgs = { ... }; }`, the evaluator executes four logical stages:

1. **Module collection and `imports` resolution**: The evaluator walks every entry in `modules`, normalizes shorthand modules (attribute sets without `options`/`config` keys are wrapped as `{ config = ...; }`), calls module functions with `{ lib, ... }` and `specialArgs`, and recursively expands every `imports` list.
2. **Option declaration collection**: All `options` attribute sets across all collected modules are merged into an option tree. Each leaf is a `mkOption` declaration carrying a `type`, optional `default`, `description`, and `apply`.
3. **Definition collection and priority merging**: All `config` blocks are gathered, `mkIf` / `mkMerge` / `mkOverride` wrappers are unwrapped into a flat list of `{ file, value }` definitions per option, and definitions are filtered by priority.
4. **Type checking and fixpoint resolution**: Each option's type (`type.merge loc defs`) validates and combines the surviving definitions into the final `config` attribute set, which is fed back as the `config` argument to every module function via `lib.fix`.

```text
modules + specialArgs
        │
        ▼
[1. Expand imports] ◄── CANNOT depend on `config` or `_module.args`
        │
        ▼
[2. Collect options] ──► Option tree (mkOption + lib.types)
        │
        ▼
[3. Unwrap mkIf / mkMerge / mkOverride] ──► Filtered definitions
        │
        ▼
[4. type.merge & lib.fix] ──► Final `config` (fed back to module functions)
```

> [!IMPORTANT]
> Phase 1 (`imports`) runs **before** the fixed point over `config` exists. Any expression inside `imports = [ ... ];` that touches `config`, `pkgs`, or `_module.args` forces the fixed point before the module list is even known, immediately triggering `infinite recursion encountered`.

## Priorities, conditionals, and merging

The module system separates *what* a module defines from *how strongly* it asserts that value.

### Priority hierarchy (`mkOverride`)

Every definition carries an integer priority (lower number wins). The standard helpers in `lib` are thin wrappers around `lib.mkOverride`:

| Helper | Priority | Typical use |
| :--- | :--- | :--- |
| `lib.mkVMOverride` | `10` | QEMU/VM test overrides (`virtualisation.*`) |
| `lib.mkForce` | `50` | Operator override of a conflicting module value |
| `lib.mkOverride N` | `N` | Custom precedence tiers in organizational modules |
| *(plain value)* | `100` | Normal user/host configuration (`mkOptionDefault` is `1500`) |
| `lib.mkDefault` | `1000` | Sensible role/profile defaults meant to be overridden |
| `lib.mkOptionDefault` | `1500` | Option-level fallback when no module sets a value |

If two definitions share the lowest priority and the option type does not support merging multiple values (for example, `types.str` or `types.bool` with conflicting values), `type.merge` aborts with a conflicting-definition error listing both source files.

### `mkIf`, `mkMerge`, and list ordering

- **`lib.mkIf cond val`**: Delays evaluating `val` until `cond` is checked. Crucially, `mkIf` pushes the condition *down* to the leaf definitions rather than hiding the module itself, so option declarations and types are still checked even when `cond` is `false`.
- **`lib.mkMerge [ a b ]`**: Combines multiple `mkIf` blocks or conditional attribute sets at the same level without triggering Nix's duplicate-key syntax error.
- **`lib.mkBefore` (`500`) / `lib.mkAfter` (`1500`) / `lib.mkOrder N`**: For `types.listOf` and `types.lines`, controls concatenation order across modules.

```nix
{ config, lib, ... }:
{
  config = lib.mkMerge [
    {
      services.nginx.enable = lib.mkDefault true;
    }
    (lib.mkIf config.services.nginx.enable {
      networking.firewall.allowedTCPPorts = lib.mkAfter [ 80 443 ];
    })
  ];
}
```

## Type system mechanics: `attrsOf` vs `lazyAttrsOf`

Choosing the wrong container type in `mkOption` is a leading cause of subtle infinite recursion in custom modules.

- **`lib.types.attrsOf elemType`**: Eagerly evaluates the *existence* and *values* of all keys when merging, and passes each element through `type.merge`. If a module inspects `builtins.attrNames config.myMap` inside a `mkIf` that also writes into `config.myMap`, `attrsOf` can force the whole map prematurely.
- **`lib.types.lazyAttrsOf elemType`**: Defers evaluating individual attribute values until a consumer indexes `config.myMap.<name>`. Use `lazyAttrsOf` whenever keys are known statically and values may reference sibling entries in `config`.
- **`lib.types.submodule` and `submoduleWith`**: Embeds a nested `evalModules` call at an option path. Use `submoduleWith { modules = [ ... ]; specialArgs = { ... }; }` when you need to pass extra arguments into nested submodules without polluting `_module.args`.
- **`lib.types.deferredModule`**: Stores raw module expressions without evaluating them immediately, allowing a parent module to collect modules from multiple places and pass them into a downstream `evalModules` (used heavily in `flake-parts` and NixOS containers).

## Inspecting evaluated modules from the CLI

You do not need to guess where a value came from or why a priority won. Every evaluated option exposes metadata under `options.<path>`:

```bash
# Inspect all definitions and their source files for an option
nix eval .#nixosConfigurations.myhost.options.networking.firewall.allowedTCPPorts.definitionsWithLocations --json | jq .

# Check the winning priority and raw merged value
nix eval .#nixosConfigurations.myhost.options.services.openssh.enable.highestPrio

# List every file that contributed a definition to an option
nix eval .#nixosConfigurations.myhost.options.environment.systemPackages.files --json
```

For standalone module debugging without a full NixOS host, evaluate `lib.evalModules` directly:

```bash
nix eval --impure --expr '
  let
    pkgs = import <nixpkgs> {};
    res = pkgs.lib.evalModules {
      modules = [
        ({ lib, ... }: {
          options.port = lib.mkOption { type = lib.types.port; default = 8080; };
        })
        ({ lib, ... }: {
          port = lib.mkDefault 9000;
        })
        { port = 8443; }
      ];
    };
  in {
    inherit (res.config) port;
    prio = res.options.port.highestPrio;
  }
' --json
```

## `specialArgs` vs `_module.args`

Both pass extra arguments (like `inputs`, `self`, or custom helper libraries) into module functions, but they behave differently in Phase 1:

- **`specialArgs`**: Available during **Phase 1 (`imports`)** as well as `options` and `config`. Passing `inputs` via `specialArgs` allows `imports = [ inputs.disko.nixosModules.disko ];`.
- **`_module.args`**: Defined inside `config`, so it is only available during **Phases 2–4**. NixOS uses `_module.args.pkgs` to construct `pkgs` from `nixpkgs.config` and `nixpkgs.overlays`. Never put `pkgs` in `specialArgs` if you want `nixpkgs.overlays` declared in modules to take effect; conversely, never put `inputs` in `_module.args` if modules need `inputs` in `imports`.

## Common failure modes and performance traps

- **Infinite recursion from `mkIf` on `imports`**: Putting `imports = lib.mkIf config.myFeature [ ./feature.nix ];` fails because `imports` must be a static list during Phase 1. Always import unconditionally and gate the module's `config` block with `lib.mkIf` inside `./feature.nix`.
- **Infinite recursion from `config` in `mkMerge` condition**: `lib.mkIf` works only when the *outer* attribute names are statically visible or inside `mkMerge`. Writing `if config.foo then { bar = 1; } else {}` directly as a module body forces `config.foo` while trying to discover which options the module defines.
- **Unbounded `listOf (submodule ...)`**: Merging large lists of submodules forces repeated list concatenation and submodule evaluation. Prefer `attrsOf (submodule ...)` (or `lazyAttrsOf`) keyed by name so each item merges in O(1) by key.
- **`_module.check = false` anti-pattern**: Disabling option checking hides typos (`services.opensh.enable = true`) silently. Keep `_module.check = true` and declare custom keys explicitly with `mkOption` or `freeformType`.

See [custom modules](../03-nixos-host/09-custom-modules.md) for authoring patterns and [evaluator internals](01-evaluator.md) for how thunks represent the fixed point in memory.
