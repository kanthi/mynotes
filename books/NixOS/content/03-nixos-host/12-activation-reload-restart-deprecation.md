---
title: Activation Reload/Restart Deprecation
---
# Activation Reload/Restart Deprecation

During `nixos-rebuild switch` or `nixos-rebuild test`, `switch-to-configuration` transitions a running host from the previous generation to the new `system.build.toplevel` closure. Invoking `systemctl reload` or `systemctl restart` inside `system.activationScripts` is an obsolete anti-pattern; modern NixOS (including the Rust-based `switch-to-configuration-ng`) manages all unit transitions declaratively through systemd unit metadata and `reloadTriggers` / `restartTriggers`.

## Why activation-script reloads and restarts fail

`system.activationScripts` are designed to materialize `/etc` symlinks, user accounts, and static state—not to manage daemon lifecycles. Calling `systemctl` inside an activation script breaks in four ways:

1. **Broken `nixos-rebuild boot` and image builds**: Activation scripts run when installing into a mounted chroot or building a VM/container image where systemd is not PID 1, causing `systemctl` calls to fail or silently no-op.
2. **Broken `nixos-rebuild dry-activate`**: `dry-activate` reports which units `switch-to-configuration` plans to stop, restart, or reload. Imperative `systemctl` calls inside `activationScripts` are invisible to `dry-activate`.
3. **Double restarts and ordering races**: `switch-to-configuration` computes a dependency-ordered diff of all systemd units *after* activation scripts finish. A service restarted inside an activation script may start against half-updated `/etc` state and then get restarted a second time.
4. **Inability to diff external config files**: When a service's configuration lives in a separate `/nix/store` file (for example, `environment.etc."foo/config.toml".source`) rather than inline in `ExecStart`, systemd alone does not see a unit file change unless a trigger is attached.

> [!WARNING]
> Do not write `system.activationScripts.<name> = "... systemctl reload foo.service ..."` in custom modules. Replace every imperative service reload or restart with `reloadTriggers` or `restartTriggers` on the target `systemd.services.<name>` unit.

## How `switch-to-configuration` decides unit transitions

When switching generations, `switch-to-configuration` compares the generated unit files in the old and new `/etc/systemd/system` trees:

![NixOS activation comparing old and new systemd generation units and X-*-Triggers to run ordered stop, reload, restart, and start transitions](../../images/diagram-nixos-activation-unit-diff.svg)

NixOS controls the transition behavior per service with three boolean unit options and two trigger lists:

| Option | Default | Behavior when unit file or triggers change |
| :--- | :--- | :--- |
| `restartIfChanged` | `true` | Restarts the active unit (`systemctl restart`) |
| `reloadIfChanged` | `false` | Reloads the unit (`systemctl reload`) instead of restarting, if `ExecReload` is set |
| `stopIfChanged` | `true` | Stops the old unit before starting the new one (vs restarting in place) |
| `reloadTriggers` | `[]` | List of strings or derivations hashed into `X-Reload-Triggers` |
| `restartTriggers` | `[]` | List of strings or derivations hashed into `X-Restart-Triggers` |

## Replacing activation hooks with `reloadTriggers` and `restartTriggers`

To make a service reload cleanly whenever an external config file or derivation changes, attach the config derivation to `reloadTriggers` and set `reloadIfChanged = true`:

```nix
{ pkgs, ... }:

let
  appConfig = pkgs.writeText "edge-proxy.conf" ''
    listen 0.0.0.0:8443
    workers 4
  '';
in
{
  environment.etc."edge-proxy/config.conf".source = appConfig;

  systemd.services.edge-proxy = {
    description = "Edge TLS Proxy";
    wantedBy = [ "multi-user.target" ];

    reloadIfChanged = true;
    reloadTriggers = [ appConfig ];

    serviceConfig = {
      ExecStart = "${pkgs.caddy}/bin/caddy run --config /etc/edge-proxy/config.conf";
      ExecReload = "${pkgs.caddy}/bin/caddy reload --config /etc/edge-proxy/config.conf";
      DynamicUser = true;
    };
  };
}
```

When `appConfig` changes, its `/nix/store` path inside `X-Reload-Triggers` changes in the generated `edge-proxy.service` unit file. `switch-to-configuration` detects the diff, keeps `edge-proxy.service` running, and runs `ExecReload` without dropping active connections.

For services that cannot reload in place (or when binary/environment changes require a full process restart), use `restartTriggers` instead:

```nix
{ pkgs, ... }:

let
  pluginBundle = pkgs.writeText "plugins.json" ''{ "metrics": true }'';
in
{
  systemd.services.worker-daemon = {
    restartTriggers = [ pluginBundle ];
    serviceConfig.ExecStart = "${pkgs.coreutils}/bin/sleep infinity";
  };
}
```

### Protecting critical infrastructure units

Services such as `sshd`, `systemd-journald`, `dbus`, and `systemd-networkd` often set `restartIfChanged = false;` or `stopIfChanged = false;` so a configuration tweak does not sever active administrative SSH sessions or drop network interfaces mid-switch. Check a unit's effective flags before assuming a `switch` will apply changes to it:

```bash
systemctl cat sshd.service | grep -E 'X-RestartIfChanged|X-StopIfChanged|X-Reload-Triggers|X-Restart-Triggers'
```

## Previewing activation transitions

Always preview unit transitions on production hosts before running `switch`:

```bash
# Show which units will be stopped, reloaded, restarted, or started
sudo nixos-rebuild dry-activate --flake .#edge-01
```

Inspect the generated unit file directly from the build output if a service restarts unexpectedly:

```bash
nix build .#nixosConfigurations.edge-01.config.system.build.toplevel
grep -E 'X-(Restart|Reload)-Triggers' result/etc/systemd/system/edge-proxy.service
```

## Common failure modes

- **Non-deterministic values in triggers**: Putting `builtins.currentTime` or impure environment variables into `restartTriggers` forces a service restart on every single `nixos-rebuild switch`, even when nothing changed. Only pass deterministic store paths, strings, or config attribute sets.
- **`reloadIfChanged = true` without `ExecReload`**: If `ExecReload` is missing on the unit, systemd rejects `systemctl reload` and `switch-to-configuration` exits non-zero. Verify `ExecReload` is defined in `serviceConfig` whenever `reloadIfChanged = true`.
- **Restarting `sshd` or `networkd` on remote hosts**: Overriding `restartIfChanged = true` on network-critical units can lock out remote deployments if the new config has a syntax or routing error. Test network and SSH changes with `nixos-rebuild test` or automated rollback tools (`deploy-rs`, `colmena`) rather than blind `switch`.
