---
title: Modular Services
---

# Modular Services

Traditional NixOS service modules (`services.<name>`) assume a single host-wide instance wired directly to `systemd.services`, `users.users`, and `networking.firewall`. That coupling prevents you from instantiating two independent copies of the same service on one host, running the exact same service definition inside a `nix develop` shell, or testing a service without booting a full NixOS VM. **Modular Services** solve this by separating *how a service runs* (its command, environment, credentials, and state contract) from *which supervisor runs it* (NixOS `systemd`, a container entrypoint, or a local process runner).

## Architecture of a Modular Service

A modular service is a self-contained module evaluated against a minimal, portable interface rather than the full NixOS `config` tree. Instead of mutating global `systemd.services.<name>`, the service module declares portable process and runtime requirements:

- **Process specification (`process.argv`):** The exact command and arguments to execute.
- **State and runtime directories:** Abstract declarations (`systemd.service.StateDirectory`, `RuntimeDirectory`, or environment variables) rather than hardcoded `/var/lib/...` paths owned by global users.
- **Supervisor adapters:** The NixOS host module (`system.services.<instanceName>`) translates each modular service instance into a dedicated `systemd` unit, while non-NixOS runners (such as `process-compose` or container wrappers) read `process.argv` and environment bindings directly.

Because each instance is evaluated in its own sub-module scope under `system.services`, multiple instances of the same service definition can run concurrently on a single NixOS host with isolated state directories and configurations.

## Defining a Modular Service

A modular service module declares `options` for its configuration and populates `config.process` and `config.systemd.service` for the host adapter. The example below defines a reusable HTTP file-server service using `pkgs.caddy`:

```nix
# modules/services/static-web.nix
{ lib, pkgs, config, ... }:
{
  options = {
    listenAddress = lib.mkOption {
      type = lib.types.str;
      default = "127.0.0.1:8080";
      description = "Address and port for Caddy to bind.";
    };

    rootDir = lib.mkOption {
      type = lib.types.path;
      description = "Directory containing static assets to serve.";
    };
  };

  config = {
    process.argv = [
      (lib.getExe pkgs.caddy)
      "file-server"
      "--listen"
      config.listenAddress
      "--root"
      (toString config.rootDir)
    ];

    systemd.service = {
      DynamicUser = true;
      NoNewPrivileges = true;
      ProtectSystem = "strict";
      ProtectHome = true;
    };
  };
}
```

Notice what is absent from this definition: there is no `users.users.caddy`, no hardcoded `/var/lib/caddy`, and no assumption that only one `static-web` instance exists on the machine.

## Instantiating Multiple Services on NixOS

On a NixOS host, import the modular service definition under `system.services.<name>` (or compose it via `imports` inside each named service instance). Each key under `system.services` becomes an independent unit:

```nix
{ pkgs, ... }:
let
  staticWebModule = ./modules/services/static-web.nix;
in
{
  system.services = {
    docs-internal = {
      imports = [ staticWebModule ];
      listenAddress = "127.0.0.1:8081";
      rootDir = "/srv/docs";
    };

    artifacts-mirror = {
      imports = [ staticWebModule ];
      listenAddress = "127.0.0.1:8082";
      rootDir = "/srv/artifacts";
    };
  };

  networking.firewall.allowedTCPPorts = [ 8081 8082 ];
}
```

NixOS generates distinct systemd units for `docs-internal` and `artifacts-mirror`. Inspect both units after `nixos-rebuild switch`:

```bash
systemctl status docs-internal.service artifacts-mirror.service
systemd-analyze security docs-internal.service
```

> [!TIP]
> Keep host-level concerns—such as `networking.firewall.allowedTCPPorts`, reverse-proxy vhosts, and backup schedules—in the host configuration rather than inside the modular service. That keeps the service module portable across hosts, containers, and developer shells.

## Legacy `services.*` vs. Modular Services

| Dimension | Legacy `services.<name>` | Modular Services (`system.services.<name>`) |
| :--- | :--- | :--- |
| Cardinality | Typically singleton (`services.nginx.enable = true`) | Multi-instance by design (`system.services.foo`, `system.services.bar`) |
| Coupling | Directly mutates `systemd`, `users`, `firewall`, `environment` | Declares portable `process.argv` and isolated unit settings |
| Reuse outside NixOS | Requires rewriting for `devShells` or OCI containers | Same module evaluates in `process-compose`, containers, and tests |
| State isolation | Shared `/var/lib/<service>` unless manually overridden | Per-instance `DynamicUser` or `StateDirectory` |
| Migration status | Majority of existing Nixpkgs modules | Adopted incrementally for new and multi-tenant services |

## Integrating with Secrets and State

Production services rarely run statelessly. When a modular service needs secrets or persistent state, avoid embedding secret paths into `process.argv` (which is world-readable in `/proc/<pid>/cmdline`). Instead, use `systemd` credentials (`LoadCredential`) and per-instance state directories:

```nix
{ lib, pkgs, config, ... }:
{
  options = {
    tokenFile = lib.mkOption {
      type = lib.types.path;
      description = "Path to the bearer token file on the host.";
    };
  };

  config = {
    process.argv = [
      (lib.getExe' pkgs.bash "bash")
      "-c"
      "exec ${lib.getExe pkgs.my-agent} --token-file \"$CREDENTIALS_DIRECTORY/api-token\""
    ];

    systemd.service = {
      DynamicUser = true;
      StateDirectory = "my-agent";
      LoadCredential = [ "api-token:${config.tokenFile}" ];
    };
  };
}
```

When `DynamicUser = true` is combined with `StateDirectory`, systemd automatically provisions `/var/lib/private/<StateDirectory>` with ownership matching the ephemeral UID allocated for that unit. If two instances of the same modular service need persistent state, parameterize `StateDirectory` with the instance name or override `systemd.service.StateDirectory` per instance so they do not share `/var/lib/private/my-agent`.

## Failure Modes

- **Port and socket collisions:** Because modular services make multi-instance deployment trivial, forgetting to override `listenAddress` or `port` across two instances causes the second unit to fail at startup with `EADDRINUSE`. Always make listening sockets required options or give each instance an explicit non-default port.
- **Shared `StateDirectory` across instances:** Hardcoding `StateDirectory = "app"` inside the reusable service module causes concurrent instances to race on the same directory. Parameterize the state directory name or set it per instance in `system.services.<name>`.
- **Host path assumptions in `devShell` runs:** Any `systemd.service.*` settings (such as `LoadCredential` or `StateDirectory`) are ignored by non-systemd process runners. Guard wrapper scripts so they fall back cleanly when `$CREDENTIALS_DIRECTORY` or `$STATE_DIRECTORY` is unset, or pass those variables explicitly in the dev runner.

For low-level systemd unit hardening and module authoring fundamentals, see [Systemd via Nix](07-systemd-via-nix.md) and [Custom Modules](09-custom-modules.md).

## Running a small application as a NixOS service

For a simple Go web service, a NixOS module can build or install the binary, create a dedicated system user, set a working directory, and manage the process with systemd. Keep runtime data under a declared persistent directory, pass secrets through a mechanism designed for secrets rather than the Nix store, and bind the service to loopback when a reverse proxy is the public entry point. Add meaningful restart limits and readiness checks, then inspect the generated unit and logs after activation. The module approach reduces hand-maintained service files and makes the application configuration part of the same reviewable system generation. Example: [a small Go service on NixOS](https://mtlynch.io/notes/simple-go-web-service-nixos/).

Additional references: [Some notes on NixOS](https://jvns.ca/blog/2024/01/01/some-notes-on-nixos/).
