---
title: Writing custom modules
---
# Writing custom modules

Custom NixOS modules turn host-specific configuration into reusable, typed interfaces. Instead of copying `systemd.services`, `users.users`, and `networking.firewall` blocks across hosts, a module declares typed `options` with `lib.mkOption` and translates them into system `config` when enabled.

## Anatomy of a custom module

A self-contained module separates its public interface (`options`) from its implementation (`config`) and validates invariants with `assertions` and `warnings`:

```nix
{ config, lib, pkgs, ... }:

let
  cfg = config.services.acmeWebhook;
in
{
  options.services.acmeWebhook = {
    enable = lib.mkEnableOption "the ACME webhook receiver";

    package = lib.mkPackageOption pkgs "hello" { };

    listenAddress = lib.mkOption {
      type = lib.types.str;
      default = "127.0.0.1";
      description = "IP address the webhook HTTP server binds to.";
    };

    port = lib.mkOption {
      type = lib.types.port;
      default = 8090;
      description = "TCP port for incoming webhook requests.";
    };

    openFirewall = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Whether to open the configured TCP port in the firewall.";
    };

    environmentFile = lib.mkOption {
      type = lib.types.nullOr lib.types.path;
      default = null;
      example = "/run/secrets/acme-webhook.env";
      description = "Optional EnvironmentFile path containing API tokens.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = cfg.port >= 1024 || cfg.listenAddress == "127.0.0.1";
        message = "services.acmeWebhook: privileged ports below 1024 require binding to 127.0.0.1 in this module.";
      }
    ];

    systemd.services.acme-webhook = {
      description = "ACME Webhook Receiver";
      wantedBy = [ "multi-user.target" ];
      after = [ "network-online.target" ];
      wants = [ "network-online.target" ];

      serviceConfig = {
        ExecStart = "${lib.getExe cfg.package} --listen ${cfg.listenAddress}:${toString cfg.port}";
        DynamicUser = true;
        StateDirectory = "acme-webhook";
        Restart = "on-failure";
        RestartSec = "5s";
        EnvironmentFile = lib.mkIf (cfg.environmentFile != null) cfg.environmentFile;
        CapabilityBoundingSet = "";
        NoNewPrivileges = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
      };
    };

    networking.firewall.allowedTCPPorts = lib.mkIf cfg.openFirewall [ cfg.port ];
  };
}
```

Notice two load-bearing details in this template:

1. `cfg` is bound once in `let` to avoid repeating `config.services.acmeWebhook` throughout `config`.
2. Every effect inside `config` is wrapped in `lib.mkIf cfg.enable`. Importing a module must never alter a host's behavior until `enable = true` is explicitly set.

## Option types and submodules

Choosing strict types from `lib.types` catches configuration errors at evaluation time before building a single derivation.

| Type | Validates | Example |
| :--- | :--- | :--- |
| `types.bool` | Boolean | `true` |
| `types.str` | String (single or multi-line) | `"edge-01"` |
| `types.port` | Integer `0..65535` | `8443` |
| `types.package` | Derivation | `pkgs.caddy` |
| `types.path` | Filesystem path or store path string | `/run/secrets/key` |
| `types.enum [ ... ]` | Fixed set of allowed values | `types.enum [ "info" "warn" "error" ]` |
| `types.nullOr t` | Either `null` or type `t` | `types.nullOr types.path` |
| `types.listOf t` | Homogeneous list | `types.listOf types.str` |
| `types.attrsOf t` | Attribute set with homogeneous values | `types.attrsOf types.port` |

### Multi-instance options with `types.submodule`

When a service manages multiple named instances (such as virtual hosts, backup jobs, or tunnels), use `types.attrsOf (types.submodule ...)`. Inside a submodule, the `name` argument automatically receives the attribute key:

```nix
{ lib, ... }:

{
  options.services.backupJobs = lib.mkOption {
    default = { };
    description = "Declarative backup targets keyed by job name.";
    type = lib.types.attrsOf (
      lib.types.submodule (
        { name, ... }:
        {
          options = {
            source = lib.mkOption {
              type = lib.types.path;
              description = "Directory to archive for job ${name}.";
            };
            schedule = lib.mkOption {
              type = lib.types.str;
              default = "daily";
              description = "systemd OnCalendar schedule.";
            };
          };
        }
      )
    );
  };
}
```

Avoid `types.attrs` or `types.anything` for structured configuration. Unstructured attribute sets bypass type checking, skip default merging across modules, and hide typos until runtime.

## Generated documentation and `defaultText`

When an option's `default` evaluates a `pkgs` attribute or a complex expression, documentation generators (`nixos-options` or `nixosOptionsDoc`) cannot print the raw derivation cleanly. Supply `defaultText = lib.literalExpression "pkgs.hello";` or use `lib.mkPackageOption`, which sets `type`, `default`, and `defaultText` automatically:

```nix
package = lib.mkPackageOption pkgs "caddy" { };
```

## Assertions, warnings, and deprecations

Use `assertions` for invalid combinations that must abort evaluation, and `warnings` for soft deprecations or risky settings:

```nix
config = lib.mkIf cfg.enable {
  assertions = [
    {
      assertion = cfg.tlsCert != null -> cfg.tlsKey != null;
      message = "services.myApp: tlsKey must be set when tlsCert is provided.";
    }
  ];

  warnings = lib.optional (cfg.listenAddress == "0.0.0.0" && !cfg.openFirewall)
    "services.myApp: listening on 0.0.0.0 while openFirewall is false.";
};
```

When renaming or removing an option in a shared module library, use NixOS's built-in migration helpers in `imports` so downstream hosts receive clear upgrade messages instead of broken evaluations:

```nix
{ lib, ... }:

{
  imports = [
    (lib.mkRenamedOptionModule
      [ "services" "myApp" "listenPort" ]
      [ "services" "myApp" "port" ])
    (lib.mkRemovedOptionModule
      [ "services" "myApp" "legacyMode" ]
      "Use services.myApp.mode = \"compat\" instead.")
  ];
}
```

## Testing custom modules

Verify custom modules in `flake.nix` checks using `pkgs.testers.runNixOSTest` (or `lib.evalModules` for fast pure-evaluation unit checks). A VM test boots a real NixOS guest with your module enabled and asserts systemd unit health and network behavior:

```nix
pkgs.testers.runNixOSTest {
  name = "acme-webhook-test";
  nodes.machine = { ... }: {
    imports = [ ./modules/acme-webhook.nix ];
    services.acmeWebhook.enable = true;
  };
  testScript = ''
    machine.wait_for_unit("acme-webhook.service")
    machine.wait_for_open_port(8090)
  '';
}
```

Run it directly via `nix build .#checks.x86_64-linux.acme-webhook-test`.

## Common failure modes

- **Side effects when `enable = false`**: Defining `users.users`, `systemd.services`, or `environment.systemPackages` outside `lib.mkIf cfg.enable` activates those resources on every host that imports the module.
- **Infinite recursion from `config` in `options`**: Never reference `config` inside an `options` declaration's `default` or `type` unless using `lib.mkDefault` inside `config` instead. Option declarations must be evaluable before `config` is resolved.
- **Leaking store paths for secrets**: Never accept plaintext secrets in `types.str` options that get interpolated into `ExecStart` or `pkgs.writeText`. Always accept `types.path` (or `types.nullOr types.path`) pointing to runtime files under `/run/secrets/` managed by `sops-nix` or `agenix`.

## Wrap an upstream service with a stable module interface

A custom module can turn a service's configuration files into typed NixOS options, so hosts declare intent rather than hand-writing generated files. Before extending an upstream package, sketch the desired option interface and identify existing users that need a migration path. Keep old behavior when new options are absent, emit a deprecation warning when appropriate, and only remove the old interface in a planned breaking change. Avoid generating two competing sources of truth for the same config file. A homelab dashboard module provides a case study in wrapping an upstream application's settings while evolving its interface: [Homepage on NixOS](https://jnsgr.uk/2024/03/a-homelab-dashboard-for-nixos/).

## Module interfaces are operational contracts

A service module hides implementation detail behind convenient options, but that convenience depends on predictable defaults and clear dependencies. Document which services, users, ports, and filesystem paths an option changes; expose typed settings for meaningful variation; and test the combinations the module claims to support. Avoid relying on undocumented interactions among modules, especially when a service depends on firewall, DNS, or storage behavior. This interface-design concern recurs in the [Nix community's discussion of module contracts](https://lwn.net/SubscriberLink/965631/f3db6d3dde3f83cb/).
