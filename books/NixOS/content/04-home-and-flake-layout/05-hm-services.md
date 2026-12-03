---
title: Home Manager user services
---

# Home Manager user services

Home Manager manages per-user background processes through `systemd --user`—an independent systemd instance spawned per UID under `user@<uid>.service`. Unlike NixOS system services (`systemd.services`), user units run with the user's own permissions, share `$XDG_RUNTIME_DIR` (`/run/user/$UID`), and attach to the user D-Bus session and graphical targets.

## User Units vs. System Daemons

Use system services for host-wide infrastructure (databases, reverse proxies, firewall, hardware daemons). Use Home Manager user services for:

- Credential agents (`ssh-agent`, `gpg-agent`)
- Desktop session daemons (notification daemons like `mako`/`dunst`, idle managers like `swayidle`, display layout managers like `kanshi`)
- User-scoped sync or backup timers (`syncthing`, `rclone`, `restic` user backups)
- Rootless container sockets or local user proxies

> [!NOTE]
> User services are evaluated and linked into `~/.config/systemd/user/` during Home Manager activation. They are only started automatically if `systemd.user.startServices` is configured and the user has an active `systemd --user` instance.

## Activation Strategy: `sd-switch`

By default in older setups, Home Manager used `"suggest"` (printing commands to run manually) or `"legacy"` for restarting changed user units. Set `systemd.user.startServices = "sd-switch";` so Home Manager diffs the old and new unit directories and atomically stops, reloads, and starts only the units that changed:

```nix
# homes/alice/services.nix
{ ... }:
{
  systemd.user.startServices = "sd-switch";
}
```

## Built-in Home Manager Service Modules

Home Manager provides typed `services.*` modules that generate both the configuration file and the corresponding `systemd.user.services` unit with hardened defaults:

```nix
# homes/alice/services.nix
{ pkgs, ... }:
{
  systemd.user.startServices = "sd-switch";

  services.ssh-agent.enable = true;

  services.gpg-agent = {
    enable = true;
    enableZshIntegration = true;
    defaultCacheTtl = 3600;
    maxCacheTtl = 14400;
    pinentry.package = pkgs.pinentry-tty;
  };

  services.syncthing = {
    enable = true;
    tray.enable = false;
  };

  services.mako = {
    enable = true;
    settings = {
      default-timeout = 5000;
      border-radius = 6;
    };
  };
}
```

When using `services.ssh-agent`, ensure `SSH_AUTH_SOCK` is exported to your shell (`$XDG_RUNTIME_DIR/ssh-agent`). Home Manager's module sets this automatically via `home.sessionVariables` / shell integration, provided you do not simultaneously enable `programs.ssh.startAgent` or `services.gnome.gnome-keyring` which compete for `SSH_AUTH_SOCK`.

## Custom User Services and Timers

When no built-in `services.*` module exists, declare units directly under `systemd.user.services` and `systemd.user.timers`. Always reference packages by full store path (`${pkgs.<name>}/bin/<cmd>`) or `lib.getExe` because `systemd --user` starts with a minimal `PATH` and does not source `~/.zshrc` or `~/.profile`.

```nix
# homes/alice/backup-timer.nix
{ config, lib, pkgs, ... }:
let
  syncScript = pkgs.writeShellApplication {
    name = "sync-notes";
    runtimeInputs = [ pkgs.rsync pkgs.openssh ];
    text = ''
      rsync -az --delete \
        "${config.home.homeDirectory}/notes/" \
        "backup-host:backups/notes/"
    '';
  };
in
{
  systemd.user.services.sync-notes = {
    Unit = {
      Description = "Sync local notes directory to backup host";
      After = [ "network-online.target" ];
      Wants = [ "network-online.target" ];
    };
    Service = {
      Type = "oneshot";
      ExecStart = lib.getExe syncScript;
      # Harden user unit even without root
      NoNewPrivileges = true;
      PrivateTmp = true;
    };
  };

  systemd.user.timers.sync-notes = {
    Unit = {
      Description = "Hourly notes sync timer";
    };
    Timer = {
      OnCalendar = "hourly";
      Persistent = true;
      RandomizedDelaySec = "5m";
    };
    Install = {
      WantedBy = [ "timers.target" ];
    };
  };
}
```

Using `pkgs.writeShellApplication` guarantees that `rsync` and `ssh` are embedded in the script's `PATH`, runs `shellcheck` at build time, and enables `set -euo pipefail`.

## Target Selection: `default.target` vs. `graphical-session.target`

Graphical user services (status bars, clipboard managers, Wayland output daemons) must bind to `graphical-session.target` rather than `default.target`. If a Wayland service starts under `default.target` before `WAYLAND_DISPLAY` and `DBUS_SESSION_BUS_ADDRESS` are imported into `systemd --user`, it crashes immediately.

```nix
systemd.user.services.kanshi = {
  Unit = {
    Description = "Dynamic display configuration";
    PartOf = [ "graphical-session.target" ];
    After = [ "graphical-session.target" ];
  };
  Service = {
    ExecStart = "${pkgs.kanshi}/bin/kanshi";
    Restart = "on-failure";
    RestartSec = 3;
  };
  Install = {
    WantedBy = [ "graphical-session.target" ];
  };
};
```

> [!WARNING]
> On custom Wayland compositors started outside a full desktop module (such as Hyprland or Sway configured manually), `graphical-session.target` is only reached if the compositor or session wrapper runs `systemctl --user import-environment WAYLAND_DISPLAY XDG_CURRENT_DESKTOP` and starts `graphical-session.target`. NixOS desktop modules (`programs.hyprland.enable`, `programs.sway.enable`) handle this via `uwsm` or `dbus-update-activation-environment`.

## Persistence Across Logouts: `linger`

By default, systemd stops `user@<uid>.service` when the user's last interactive login session closes. For headless servers or workstations where `syncthing` or scheduled timers must run continuously, enable lingering in the NixOS host configuration:

```nix
# hosts/server/default.nix
{ ... }:
{
  users.users.alice.linger = true;
}
```

Verify lingering state on the host:

```bash
loginctl show-user alice --property=Linger
```

## Inspecting and Debugging User Services

Never run `systemctl --user` with `sudo`; `sudo` drops `$XDG_RUNTIME_DIR` and `$DBUS_SESSION_BUS_ADDRESS`, causing `Failed to connect to bus` errors.

```bash
# List active and failed user units
systemctl --user list-units --state=running,failed

# Inspect a specific unit and its timer schedule
systemctl --user status sync-notes.service
systemctl --user list-timers --all

# Follow logs for a user service
journalctl --user -u sync-notes.service -n 50 --no-pager

# Check environment variables visible to systemd --user
systemctl --user show-environment
```

## Common Failure Modes

| Symptom | Root Cause | Resolution |
|---|---|---|
| `ExecStart` fails with `status=203/EXEC` or `command not found` | Relative binary name used without Nix store path or `writeShellApplication` | Use `${pkgs.pkg}/bin/cmd`, `lib.getExe`, or `pkgs.writeShellApplication` |
| Wayland daemon fails on login with `cannot open display` | Unit uses `WantedBy = [ "default.target" ]` instead of `graphical-session.target` | Bind `PartOf`, `After`, and `WantedBy` to `graphical-session.target` |
| User timer never runs while logged out | User lingering is disabled | Set `users.users.<name>.linger = true;` in NixOS configuration |
| `sd-switch` fails during `nixos-rebuild switch` | Unit was removed or its `Install` section is invalid while still enabled | Inspect `journalctl --user -xe`, reload daemon (`systemctl --user daemon-reload`), and re-run switch |
| Multiple agents overwrite `SSH_AUTH_SOCK` | Both `services.ssh-agent` and `gnome-keyring` or `gpg-agent.enableSshSupport` are enabled | Keep exactly one SSH agent provider enabled |
