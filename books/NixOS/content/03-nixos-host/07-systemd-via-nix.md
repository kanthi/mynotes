---
title: systemd via Nix
---

# systemd via Nix

NixOS compiles `systemd.services`, `systemd.timers`, `systemd.sockets`, `systemd.targets`, and `systemd.tmpfiles.rules` directly into unit files inside `/nix/store/...-unit-<name>/` and links them into `/etc/systemd/system`. Because every unit file is store-addressed, `nixos-rebuild switch` diffs the old and new unit trees to decide whether to `daemon-reload`, restart, or reload each service.

## Anatomy of a `systemd.services.<name>` declaration

A minimal, production-grade custom service avoids inline shell scripts with hardcoded `/usr/bin` paths, passes package references via Nix interpolation (`${pkgs.python3}/bin/python3`), and pins runtime state via systemd's native directory directives:

```nix
{ pkgs, ... }:

{
  systemd.services.webhook-relay = {
    description = "Internal Webhook Relay";
    wantedBy = [ "multi-user.target" ];
    after = [ "network-online.target" ];
    wants = [ "network-online.target" ];

    # NixOS adds these packages to the unit's PATH automatically
    path = [ pkgs.curl pkgs.jq ];

    serviceConfig = {
      Type = "simple";
      ExecStart = "${pkgs.python3}/bin/python3 ${./scripts/relay.py}";
      Restart = "on-failure";
      RestartSec = "5s";

      # Ephemeral / dynamic user or dedicated system user
      DynamicUser = true;
      StateDirectory = "webhook-relay";
      RuntimeDirectory = "webhook-relay";
      EnvironmentFile = "/run/secrets/webhook-relay.env";
    };
  };
}
```

### `script` vs `serviceConfig.ExecStart`

- **`serviceConfig.ExecStart`**: Executes the target binary directly as PID 1 of the service cgroup. Preferred for compiled binaries and single-command daemons because signals (`SIGTERM`, `SIGHUP`) reach the process without a shell wrapper.
- **`script`**: NixOS wraps the string in a generated `/nix/store/...-unit-script-<name>` bash script (`set -e` is **not** enabled automatically—add `set -euo pipefail` if needed) and sets `ExecStart` to that wrapper. Use `script` only when pre-flight shell logic is unavoidable; otherwise use `ExecStart` + `ExecStartPre`.

> [!WARNING]
> Never embed secrets inside `systemd.services.<name>.environment` or `script`. Every value in a NixOS unit definition is written in plaintext to `/nix/store`, which is world-readable by any local user. Pass secrets through `serviceConfig.EnvironmentFile` or `serviceConfig.LoadCredential` pointing to runtime-decrypted files under `/run/secrets/`.

## Built-in systemd sandboxing and hardening

Apply least-privilege sandboxing inside `serviceConfig` for every network-facing or custom service:

```nix
{
  systemd.services.webhook-relay.serviceConfig = {
    NoNewPrivileges = true;
    PrivateTmp = true;
    PrivateDevices = true;
    ProtectSystem = "strict";
    ProtectHome = true;
    ProtectKernelTunables = true;
    ProtectKernelModules = true;
    ProtectControlGroups = true;
    RestrictNamespaces = true;
    RestrictRealtime = true;
    LockPersonality = true;
    MemoryDenyWriteExecute = true; # Disable only for JIT runtimes (Node, JVM, V8)
    CapabilityBoundingSet = "";
    SystemCallFilter = [ "@system-service" "~@privileged" "~@resources" ];
    SystemCallArchitectures = "native";
  };
}
```

Audit any unit's effective exposure score (0.0 = maximally hardened, 10.0 = completely exposed) with:

```bash
systemd-analyze security webhook-relay.service
```

## Timers instead of cron

`systemd.timers` replace `services.cron` with structured journald logging, randomized jitter (`RandomizedDelaySec`), missed-run catchup (`Persistent = true`), and dependency ordering:

```nix
{ pkgs, ... }:

{
  systemd.services.prune-artifacts = {
    description = "Prune stale build artifacts";
    serviceConfig = {
      Type = "oneshot";
      ExecStart = "${pkgs.findutils}/bin/find /var/lib/artifacts -type f -mtime +14 -delete";
    };
  };

  systemd.timers.prune-artifacts = {
    description = "Daily artifact pruning";
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnCalendar = "03:30";
      RandomizedDelaySec = "15m";
      Persistent = true;
    };
  };
}
```

Verify timer schedules and next trigger times with `systemctl list-timers --all` and test calendar expressions with `systemd-analyze calendar "03:30"`.

## Declarative directories with `systemd.tmpfiles.rules`

When a service needs pre-existing directories, ownership, or permissions outside `StateDirectory=` (which systemd creates automatically under `/var/lib`), declare `systemd.tmpfiles.rules` instead of writing imperative `mkdir`/`chown` activation scripts:

```nix
{
  systemd.tmpfiles.rules = [
    # Type Path                  Mode  User       Group      Age Argument
    "d     /srv/uploads          0750  app-worker app-worker -   -"
    "z     /srv/uploads          0750  app-worker app-worker -   -"
  ];
}
```

`d` creates the directory if missing; `z` enforces mode and ownership on existing files/directories on every `systemd-tmpfiles` run.

## Extending upstream NixOS module units

To harden or tweak a unit defined by an upstream NixOS module (for example `services.caddy` or `services.postgresql`), merge attributes directly into `systemd.services.<name>`—the NixOS module system merges attrsets cleanly without duplicating the unit:

```nix
{
  systemd.services.caddy.serviceConfig = {
    LimitNOFILE = 65536;
    RestartSec = "3s";
  };
}
```

If an upstream module sets a `serviceConfig` key you need to replace rather than append, use `lib.mkForce`. For details on how NixOS decides whether to reload or restart modified units during `switch`, see [activation, reload, restart, and deprecation](12-activation-reload-restart-deprecation.md).

## Failure modes and diagnostics

- **Service fails with `status=203/EXEC` or `No such file or directory`**: Either `ExecStart` references a bare command instead of `${pkgs.<pkg>}/bin/<cmd>`, or a script's shebang points to `/bin/bash` instead of `pkgs.writeShellApplication` / `${pkgs.bash}/bin/bash`.
- **`status=226/NAMESPACE` on startup**: `ProtectSystem = "strict"` or `ReadWritePaths` conflicts with a path that does not exist yet. Ensure the parent directory exists via `StateDirectory=` or `systemd.tmpfiles.rules`.
- **`MemoryDenyWriteExecute = true` segfaults JIT runtimes**: V8/Node.js, JVM, LuaJIT, and some Python C extensions allocate W^X memory pages. Remove `MemoryDenyWriteExecute = true` for those runtimes.
- **Unit does not start on boot despite `enable = true`**: Missing `wantedBy = [ "multi-user.target" ];` (for services) or `wantedBy = [ "timers.target" ];` (for timers). Verify with `systemctl is-enabled <unit>`.

### Scheduled system jobs with an explicit runtime

For a recurring task, model the command, runtime environment, and schedule as NixOS data. `path` makes selected packages available to a shell script; `environment` provides ordinary configuration values; and `serviceConfig.User` gives the job a deliberate identity. Keep scripts in the repository and include them in the derivation so a host rebuild updates the executable and its dependencies together.

```nix
{ config, pkgs, ... }: {
  systemd.services.refresh-image-index = {
    description = "Refresh the image index";
    path = [ pkgs.rclone pkgs.sqlite ];
    environment.DARKTABLE_PATH = "${pkgs.darktable}";
    script = builtins.readFile ./scripts/refresh-image-index.sh;
    serviceConfig = {
      Type = "oneshot";
      User = config.users.users.imageIndexer.name;
    };
    startAt = "daily";
  };
}
```

For an hourly job, set `startAt = "hourly"`; use an explicit timer unit when you need timer-specific behavior such as randomized delay or catching up missed runs. Inspect logs with `journalctl -u refresh-image-index.service` and upcoming schedules with `systemctl list-timers --all`. System units use system `systemctl` and `journalctl` commands; add `--user` only for units declared in the user's systemd manager.

Source note: [systemd services and timers in NixOS](https://paperless.blog/systemd-services-and-timers-in-nixos).

