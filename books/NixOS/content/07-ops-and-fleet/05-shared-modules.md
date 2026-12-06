---
title: Shared modules across hosts
---

# Shared modules across hosts

Copying configuration blocks between `hosts/web-01/configuration.nix` and `hosts/db-01/configuration.nix` creates configuration drift within weeks. A kernel sysctl tweak, an SSH hardening rule, or a Prometheus exporter port gets updated on one host and forgotten on three others. The NixOS module system solves this by letting you define typed, composable interfaces once and import them selectively across every machine in a fleet.

## Layering Modules, Profiles, and Hosts

A maintainable multi-host repository separates configuration into three distinct layers:

1. **Capability modules (`modules/nixos/`)**: Self-contained modules that expose typed `options` under a custom namespace (for example, `fleet.*`). Enabling a module should do nothing until a host opts in via `enable = true`.
2. **Role profiles (`profiles/`)**: Opinionated compositions of capability modules and standard NixOS options representing a machine class—such as `profiles/base.nix`, `profiles/server.nix`, or `profiles/workstation.nix`.
3. **Host definitions (`hosts/<hostname>/`)**: Machine-specific facts only—`hardware-configuration.nix`, `disk-config.nix`, static IP addresses, `networking.hostName`, `system.stateVersion`, and which roles or capability modules are enabled.

```text
flake.nix
├── modules/nixos/
│   ├── observability-agent.nix   # Typed capability module (fleet.observability.*)
│   └── ssh-hardening.nix         # Typed capability module (fleet.sshHardening.*)
├── profiles/
│   ├── base.nix                  # Common baseline (locales, nix.settings, ssh-hardening)
│   └── web-node.nix              # Imports base.nix + enables observability + firewall rules
└── hosts/
    ├── web-01/
    │   ├── configuration.nix     # Hostname, IPs, imports profiles/web-node.nix
    │   └── hardware-configuration.nix
    └── db-01/
        ├── configuration.nix     # Hostname, IPs, imports profiles/base.nix + custom DB options
        └── hardware-configuration.nix
```

## Designing Typed Module Options

Avoid passing raw attribute sets through `specialArgs` to toggle behavior in shared files. `specialArgs` bypasses type checking, hides defaults, and makes modules impossible to reuse outside your specific flake. Instead, declare explicit options with `lib.mkOption` and `lib.types`:

```nix
# modules/nixos/observability-agent.nix
{ config, lib, ... }:
let
  cfg = config.fleet.observability;
in
{
  options.fleet.observability = {
    enable = lib.mkEnableOption "fleet node metrics and log shipping";

    metricsPort = lib.mkOption {
      type = lib.types.port;
      default = 9100;
      description = "TCP port for the Prometheus node exporter.";
    };

    scrapeCidrs = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ "10.0.0.0/8" ];
      description = "CIDR blocks allowed to reach the metrics port.";
    };

    environment = lib.mkOption {
      type = lib.types.enum [ "dev" "staging" "prod" ];
      default = "prod";
      description = "Deployment environment label attached to exported metrics.";
    };
  };

  config = lib.mkIf cfg.enable {
    services.prometheus.exporters.node = {
      enable = true;
      port = cfg.metricsPort;
      enabledCollectors = [ "systemd" "processes" ];
      extraFlags = [ "--collector.textfile.directory=/var/lib/node_exporter" ];
    };

    networking.firewall.extraInputRules = lib.concatMapStringsSep "\n" (cidr: ''
      ip saddr ${cidr} tcp dport ${toString cfg.metricsPort} accept
    '') cfg.scrapeCidrs;

    assertions = [
      {
        assertion = cfg.scrapeCidrs != [ ];
        message = "fleet.observability.scrapeCidrs must contain at least one CIDR when enabled.";
      }
    ];
  };
}
```

### Priority Rules: `mkDefault` vs. `mkForce`

Shared modules and profiles frequently set sensible defaults that individual hosts need to override. Use `lib.mkDefault` (priority `1000`) in shared profiles so any host setting (default priority `100`) overrides it cleanly without conflicts:

```nix
# profiles/base.nix
{ lib, ... }:
{
  services.openssh = {
    enable = lib.mkDefault true;
    settings = {
      PasswordAuthentication = lib.mkDefault false;
      PermitRootLogin = lib.mkDefault "no";
    };
  };
}
```

Reserve `lib.mkForce` (priority `50`) for emergency overrides or test harnesses. When two shared modules both use `lib.mkForce` on the same option, evaluation fails with a conflicting definition error.

## Wiring Shared Modules in `flake.nix`

Exporting your shared modules under `flake.nixosModules` makes them discoverable to `nix flake check` and reusable by downstream flakes:

```nix
# flake.nix
{
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";

  outputs = { self, nixpkgs, ... }:
  let
    mkHost = { system ? "x86_64-linux", modules }:
      nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [
          self.nixosModules.observability-agent
          ./profiles/base.nix
        ] ++ modules;
      };
  in
  {
    nixosModules.observability-agent = import ./modules/nixos/observability-agent.nix;

    nixosConfigurations = {
      web-01 = mkHost {
        modules = [ ./hosts/web-01/configuration.nix ];
      };
      db-01 = mkHost {
        modules = [ ./hosts/db-01/configuration.nix ];
      };
    };
  };
}
```

Each host then configures only what differs:

```nix
# hosts/web-01/configuration.nix
{ ... }:
{
  imports = [ ./hardware-configuration.nix ];

  networking.hostName = "web-01";
  system.stateVersion = "25.05";

  fleet.observability = {
    enable = true;
    environment = "prod";
    scrapeCidrs = [ "10.10.0.0/16" ];
  };
}
```

> [!TIP]
> Keep `mkHost` minimal. Putting conditional logic inside `flake.nix` (`if hostname == "db-01" then ...`) fractures your configuration across two places—`flake.nix` and `hosts/`. Let `hosts/<name>/configuration.nix` own every per-host decision.

## Assertions and Warnings as Guardrails

Shared modules should fail fast during evaluation when a host configures an incompatible combination of options. Use `assertions` for hard errors and `warnings` for non-fatal deprecation notices:

```nix
config = lib.mkIf cfg.enable {
  warnings = lib.optional (cfg.environment == "dev")
    "fleet.observability is running with environment = \"dev\" on ${config.networking.hostName}.";

  assertions = [
    {
      assertion = config.networking.nftables.enable;
      message = "fleet.observability.scrapeCidrs requires networking.nftables.enable = true.";
    }
  ];
};
```

Because `assertions` are evaluated whenever `system.build.toplevel` is built, `nix flake check` catches misconfigured hosts before any deployment tool opens an SSH connection.

## Failure Modes

### Infinite Recursion from Conditional `imports`

Wrapping `imports` inside `lib.mkIf` causes NixOS module evaluation to fail with `error: infinite recursion encountered`:

```nix
# Broken: imports cannot depend on config
{ config, lib, ... }:
{
  config = lib.mkIf config.fleet.observability.enable {
    imports = [ ./extra-collector.nix ];
  };
}
```

The module evaluator must resolve all `imports` before it can compute `config`. Always place `imports` unconditionally at the top level of the module and guard the imported module's `config` block with `lib.mkIf` instead.

### Overusing `specialArgs` for Per-Host Data

Passing `hostConfig` or `pkgs-unstable` through `specialArgs` creates hidden dependencies that break standalone module evaluation. Use `specialArgs` only for `inputs` (or `self`), and express all host-level settings through typed module options.

### Implicitly Assuming `networking.nftables` vs. `iptables`

Shared firewall modules that append raw `iptables` rules in `networking.firewall.extraCommands` silently break when a host enables `networking.nftables.enable = true`. Either standardize the entire fleet on `nftables` in `profiles/base.nix` and assert it, or use backend-agnostic options like `networking.firewall.allowedTCPPorts` and `networking.firewall.interfaces.<name>.allowedTCPPorts`.

## Reuse server profiles carefully

Community server-profile collections can provide a tested starting point for common settings such as SSH, firewall policy, and service defaults. Treat a profile as another module dependency: pin its revision, confirm which nixpkgs versions it supports, read its option priorities, and check whether its defaults fit the host's threat model. Avoid importing a broad profile without reviewing the resulting system configuration. Example: [SrvOS server profiles](https://github.com/nix-community/srvos).

## Reusing tested server defaults

A shared server profile can encode defaults that otherwise drift between hosts: firewall enablement, hardened SSH, serial-console support, immutable user management, and provider-specific hardware settings. Keep the profile composable so a host can import the generic server policy plus only the hardware mixins it needs. Pin its nixpkgs relationship and test upgrades against representative hosts; shared policy makes fixes easier to distribute, but also makes a bad default affect every consumer.

Projects such as [SrvOS](https://github.com/numtide/srvos) are useful examples of this pattern. Treat such a module collection as a reviewed dependency: inspect the options it sets, check how it composes with your own modules, and keep provider assumptions separate from common server policy.

Additional references: [SrvOS user guide](https://nix-community.github.io/srvos/).
