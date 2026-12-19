---
title: Modules as a consumer
---
# Modules as a consumer

NixOS builds a complete operating system configuration by evaluating a set of modules with `lib.evalModules` and merging their attribute sets into a single fixed-point `config`. Every module is a Nix function (or plain attribute set) that receives `config`, `pkgs`, `lib`, and `options` as arguments and returns declarations for `imports`, `options`, and `config`.

![NixOS module evaluation and fixed-point merging pipeline](../../images/nix-module-merge.svg)

## The module function signature

A standard NixOS configuration module takes an attribute set of module arguments and returns an attribute set of configuration values:

```nix
{ config, pkgs, lib, ... }:

{
  imports = [
    ./hardware-configuration.nix
  ];

  services.nginx.enable = true;
  environment.systemPackages = [ pkgs.curl ];
}
```

The ellipsis (`...`) is required whenever a module does not list every argument passed by `evalModules` (such as `options`, `modulesPath`, or `specialArgs` like `inputs`). Omitting `...` causes an evaluation error as soon as the module system passes an extra argument.

> [!NOTE]
> `config` inside a module always refers to the *final merged configuration* of the entire system, not just the values defined in the current file. Because Nix is lazily evaluated, one module can read `config.networking.hostName` even if another module defines it.

### Shorthand vs explicit `options` and `config`

When a file only sets option values and does not declare new `options`, NixOS lets you write those option assignments at the top level of the returned attribute set. If a module declares `options` alongside `config`, you must wrap the option assignments inside an explicit `config = { ... };` block:

```nix
{ config, lib, ... }:

{
  imports = [ ./base.nix ];

  # Top-level shorthand is invalid once `options` or `config` is present
  config = {
    networking.firewall.enable = true;
  };
}
```

Mixing top-level option assignments with an explicit `options` or `config` key triggers an evaluation error because the module system treats any module containing `options` or `config` as using the explicit form.

## Lazy fixed-point evaluation and `imports`

The module system resolves `imports` *before* it evaluates `config`. It collects the full tree of imported modules first so it knows all declared `options` and all `config` definitions before computing the fixed point.

![NixOS module evaluation pipeline: imports tree to collecting options and definitions to type merging to final config](../../images/diagram-nixos-module-eval-pipeline.svg)

Because `imports` are resolved before `config` exists, any attempt to make `imports` depend on `config` creates an infinite recursion:

```nix
# BROKEN: infinite recursion
{ config, ... }:
{
  imports = lib.optional config.services.postgresql.enable ./pg-tuning.nix;
}
```

To conditionally apply settings from another module, import it unconditionally and gate its `config` with `lib.mkIf`:

```nix
# CORRECT: unconditional import, conditional config
{ config, lib, ... }:
{
  imports = [ ./pg-tuning.nix ];
}
```

Inside `pg-tuning.nix`, wrap the configuration in `lib.mkIf config.services.postgresql.enable { ... }`.

## Priority and ordering primitives

When multiple modules set the same option, `lib.evalModules` resolves conflicts using numeric priorities. Lower numbers win.

| Helper | Priority | Typical use |
| :--- | :--- | :--- |
| `lib.mkForce` | `50` | Host-level override of a shared profile or module default |
| Normal assignment | `100` | Standard host or role configuration |
| `lib.mkOptionDefault` | `1500` | Module-declared `default` value |
| `lib.mkDefault` | `1000` | Sensible baseline in a shared profile that hosts may override |
| `lib.mkOverride n` | `n` | Custom priority tier between modules |

When two definitions share the same priority for a scalar option (such as `bool`, `str`, or `port`), evaluation fails with a conflicting-definition error rather than silently picking one.

```nix
{ lib, ... }:

{
  # Shared baseline profile sets 1000; host can override without mkForce
  services.openssh.settings.PasswordAuthentication = lib.mkDefault false;

  # Host-specific override at normal priority (100) wins cleanly
  # networking.firewall.enable = true;

  # Emergency or strict override at priority 50 beats normal assignments
  boot.loader.systemd-boot.enable = lib.mkForce true;
}
```

### Ordering list items with `mkOrder`, `mkBefore`, and `mkAfter`

Lists (`types.listOf`) and multi-line strings (`types.lines`) concatenate across modules rather than conflicting. By default, items receive order `1000` (`lib.mkOrder 1000`). Use `lib.mkBefore` (`500`) and `lib.mkAfter` (`1500`) when evaluation order matters—for example, in `networking.firewall.extraCommands` or `environment.shellInit`:

```nix
{ lib, ... }:

{
  environment.shellInit = lib.mkBefore ''
    export EDITOR=nvim
  '';

  boot.kernelParams = lib.mkAfter [ "mitigations=off" ];
}
```

## Conditional merging: `mkIf` and `mkMerge`

Using Nix's built-in `if ... then ... else` at the top level of a `config` block forces the condition to be evaluated *before* the module system can inspect which options the module defines. If that condition reads `config`, evaluation enters infinite recursion.

`lib.mkIf` defers the condition until after the option structure is known:

```nix
{ config, lib, pkgs, ... }:

{
  config = lib.mkIf (config.networking.hostName == "edge-01") {
    services.caddy.enable = true;
    networking.firewall.allowedTCPPorts = [ 80 443 ];
  };
}
```

To combine multiple independent `mkIf` blocks or unconditional blocks in one module, pass a list to `lib.mkMerge`:

```nix
{ config, lib, ... }:

{
  config = lib.mkMerge [
    {
      time.timeZone = "UTC";
    }
    (lib.mkIf config.services.postgresql.enable {
      services.postgresql.enableTCPIP = lib.mkDefault false;
    })
    (lib.mkIf config.virtualisation.podman.enable {
      virtualisation.podman.dockerCompat = lib.mkDefault true;
    })
  ];
}
```

> [!CAUTION]
> Never use `//` (attribute set update) to combine `mkIf` or `mkMerge` blocks. The `//` operator evaluates its operands eagerly at the Nix expression level and strips or corrupts the module system's `_type = "if"` and `_type = "merge"` metadata. Always use `lib.mkMerge [ ... ]`.

## Merging semantics by option type

Different option types merge differently across modules:

- **Attribute sets (`types.attrsOf`)**: Keys are merged recursively. Two modules can set `users.users.alice.openssh.authorizedKeys.keys` and `users.users.alice.extraGroups` without conflict.
- **Lists (`types.listOf`)**: Lists are concatenated in module order (adjusted by `mkOrder`). Setting `mkForce` on a list discards definitions from lower-priority modules instead of appending to them.
- **Packages (`types.package`)**: Scalar value; two definitions at equal priority fail unless one uses `mkDefault` or `mkForce`.
- **Lines (`types.lines`)**: Strings are joined with newlines across modules.

## Inspecting evaluated options and definitions

When a host configuration behaves unexpectedly, inspect the evaluated `config` and the exact files that contributed to an option using `nix eval` from your flake directory:

```bash
# Print the final evaluated value of an option
nix eval .#nixosConfigurations.edge-01.config.services.openssh.settings

# List every file that defined a given option (crucial for tracking mkForce or conflicts)
nix eval --json .#nixosConfigurations.edge-01.options.services.openssh.settings.files
```

On a running NixOS host, `nixos-option` queries the active system configuration directly:

```bash
nixos-option services.openssh.settings
```

## Common failure modes

- **Infinite recursion in `config`**: Caused by using `if config.foo then { ... } else {}` instead of `lib.mkIf config.foo { ... }`, or by reading `config` inside `imports`.
- **Unintended list replacement with `mkForce`**: Wrapping a list like `environment.systemPackages = lib.mkForce [ pkgs.git ];` wipes out all system packages added by every other module, including essential base utilities. Use `lib.mkForce` only on scalar options or when you intentionally want to discard all other definitions.
- **Shadowing inside `lib.mkMerge`**: Putting the same scalar option at the same priority in two branches of a `lib.mkMerge` fails with a conflicting-definition error if both branches are active simultaneously. Guard mutually exclusive branches with disjoint `mkIf` conditions or assign explicit priorities.
