---
title: Automated Fleet Rollout and Disaster Recovery
---

# Automated Fleet Rollout and Disaster Recovery

Declarative host definitions only deliver reliability when rollouts are staged, automated rollbacks catch broken network or service transitions, and stateful backups are tested against real restore targets. In the `desk` fleet, `ops-01` (`10.100.0.30`) drives deployments over `wg0` using Colmena, while `db-01` (`10.100.0.21`) and `gw-01` (`10.100.0.1`) ship encrypted snapshots of `/persist` to off-site object storage with `restic`.

## Staged Fleet Deployment with Colmena

Colmena evaluates a single `colmena` flake output, builds closures on `ops-01` (or a dedicated remote builder), copies only changed store paths over SSH, and activates target hosts in dependency order.

```nix
# flake.nix (excerpt adding colmenaHive output)
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    sops-nix.url = "github:Mic92/sops-nix";
    colmena.url = "github:zhaofengli/colmena";
  };

  outputs = { self, nixpkgs, sops-nix, colmena, ... }: {
    colmenaHive = colmena.lib.makeHive {
      meta = {
        nixpkgs = import nixpkgs { system = "x86_64-linux"; };
        specialArgs = { inherit self; };
      };

      defaults = { ... }: {
        imports = [ sops-nix.nixosModules.sops ];
        deployment.buildOnTarget = false;
        deployment.targetUser = "deploy";
      };

      app-01 = {
        deployment.targetHost = "10.100.0.11";
        deployment.tags = [ "canary" "app" ];
        imports = [ ./hosts/app-01.nix ];
      };

      app-02 = {
        deployment.targetHost = "10.100.0.12";
        deployment.tags = [ "app" ];
        imports = [ ./hosts/app-02.nix ];
      };

      gw-01 = {
        deployment.targetHost = "10.100.0.1";
        deployment.tags = [ "edge" ];
        imports = [ ./hosts/gw-01.nix ];
      };

      db-01 = {
        deployment.targetHost = "10.100.0.21";
        deployment.tags = [ "stateful" ];
        imports = [ ./hosts/db-01.nix ];
      };
    };
  };
}
```

### Canary Rollout Pipeline

Never push an untested `flake.lock` bump to all five hosts simultaneously. Roll out in stages from `ops-01` using tag selectors and explicit health gates:

```bash
#!/usr/bin/env bash
set -euo pipefail

# 1. Build all closures locally on ops-01 before touching any target host
nix run nixpkgs#colmena -- build

# 2. Deploy to canary node first and verify service + WireGuard health
nix run nixpkgs#colmena -- apply --on @canary
sleep 5
curl -fsS --max-time 5 http://10.100.0.11:8080/healthz

# 3. Roll out remaining stateless app nodes and edge proxy
nix run nixpkgs#colmena -- apply --on @app,@edge
curl -fsS --max-time 5 https://api.desk.example.com/healthz

# 4. Deploy stateful database node last, using boot+reboot only when kernel/initrd changed
nix run nixpkgs#colmena -- apply --on @stateful
```

> [!CAUTION]
> Never run `colmena apply` with `deployment.allowLocalDeployment` or unchecked `switch` across `gw-01` and `db-01` if a WireGuard or `nftables` change is included. A broken `wg0` configuration drops the SSH session from `ops-01` mid-activation and leaves the host unreachable.

## Automated Rollback and Boot Counting

When a deployment breaks networking or fails a post-activation check, two complementary mechanisms restore availability without manual console intervention:

1. **Activation-time test-and-rollback**: Deploy with `colmena apply test` (or `nixos-rebuild test` / `deploy-rs` magic rollback) when modifying `nftables`, `networking.wireguard`, or `systemd` unit dependencies. If the SSH control connection drops or a confirmation timer expires, the host reverts to the previous generation.
2. **Boot-level automatic fallback (`systemd-boot` boot counting)**: On [NixOS 26.11](https://www.fosslinux.com/165035/nixos-26-11-zokor.htm)+, enable `boot.loader.systemd-boot.bootCounting.enable = true` (paired with `boot.initrd.systemd.enable = true` and `boot-complete.target` health checks). `systemd-boot` counts failed boot attempts (default `3`) and automatically moves to a generation that worked if a kernel or `initrd` upgrade panics or fails to reach `boot-complete.target` (see [Automatic boot counting with systemd-boot](../03-nixos-host/10b-systemd-boot-boot-counting.md)).

```nix
# modules/boot-safety.nix
{ ... }:
{
  boot.loader.systemd-boot = {
    enable = true;
    configurationLimit = 10;
    bootCounting = {
      enable = true;
      tries = 3;
    };
  };
  boot.initrd.systemd.enable = true;

  # Mark generation good only after multi-user.target and wg0 succeed
  systemd.services.systemd-bless-boot.after = [ "wireguard-wg0.service" ];
}
```

## Crash-Consistent Backups of `/persist`

In an ephemeral-root architecture, `/nix/store` and `/` are disposable; only `/persist` on `db-01` and `gw-01` requires backup. Running `restic` directly against a live PostgreSQL `dataDir` produces torn pages and corrupted WAL segments.

Configure `services.restic.backups` on `db-01` with a `backupPrepareCommand` that creates a consistent logical dump (or triggers a Btrfs read-only snapshot around `pg_backup_start` / `pg_backup_stop`), while excluding the live `pg_wal` and mutable data directory from raw file-level copying:

```nix
# modules/backups-db.nix
{ config, pkgs, ... }:
{
  sops.secrets."restic/repo_password" = { mode = "0400"; };
  sops.secrets."restic/s3_env" = { mode = "0400"; };

  services.restic.backups.db-persist = {
    initialize = true;
    repository = "s3:https://s3.eu-central-1.amazonaws.com/desk-backups/db-01";
    passwordFile = config.sops.secrets."restic/repo_password".path;
    environmentFile = config.sops.secrets."restic/s3_env".path;

    paths = [
      "/persist/pg-dumps"
      "/persist/etc/ssh"
      "/persist/postgresql/certs"
    ];

    backupPrepareCommand = ''
      mkdir -p /persist/pg-dumps
      ${pkgs.util-linux}/bin/runuser -u postgres -- \
        ${config.services.postgresql.package}/bin/pg_dumpall --clean --if-exists \
        > /persist/pg-dumps/all-databases.sql.tmp
      mv /persist/pg-dumps/all-databases.sql.tmp /persist/pg-dumps/all-databases.sql
    '';

    pruneOpts = [
      "--keep-daily 7"
      "--keep-weekly 4"
      "--keep-monthly 6"
    ];

    timerConfig = {
      OnCalendar = "02:15";
      RandomizedDelaySec = "10m";
      Persistent = true;
    };
  };
}
```

> [!IMPORTANT]
> Store the `restic` repository password and S3 credentials in `sops-nix` **and** in an offline break-glass vault (such as a hardware-encrypted password manager). If `db-01` suffers total disk loss, the SOPS age key on `db-01` is gone too, so recovery requires `ops_admin` to decrypt the credentials.

## Disaster Recovery Drills

A backup that has never been restored is an unverified assumption. Automate monthly recovery drills by provisioning a replacement node or local QEMU VM and restoring both the NixOS configuration and `/persist` data.

### Rebuilding a Stateless Node (`app-01`)

Because `app-01` and `app-02` hold no state beyond their SSH host key, `nixos-anywhere` reprovisions a replacement host from a rescue ISO in minutes:

```bash
# Provision a replacement app-01 with Disko partitioning and persisted SSH host key
nix run github:nix-community/nixos-anywhere -- \
  --flake .#app-01 \
  --extra-files ./recovery-keys/app-01 \
  root@203.0.113.11
```

### Restoring `db-01` from Restic

On a freshly provisioned `db-01` (with `postgresql.service` stopped), pull the latest snapshot and replay the SQL dump:

```bash
# Stop PostgreSQL before restoring state
systemctl stop postgresql.service

# Restore the latest snapshot to a staging directory
restic -r s3:https://s3.eu-central-1.amazonaws.com/desk-backups/db-01 \
  restore latest --target /persist/restore

# Start PostgreSQL on a clean dataDir, then replay the logical dump
systemctl start postgresql.service
runuser -u postgres -- psql -f /persist/restore/persist/pg-dumps/all-databases.sql
```

## Failure-Mode Analysis

| Failure Mode | Symptom | Root Cause | Prevention |
|---|---|---|---|
| Corrupted PostgreSQL restore | `PANIC: could not locate a valid checkpoint record` | `restic` copied live `/persist/postgresql/17` without quiescing | Dump via `pg_dumpall` or pair `pg_backup_start()` with an atomic Btrfs snapshot |
| Fleet-wide outage on bad push | `app-01`, `app-02`, and `gw-01` all fail health checks | `colmena apply` targeted all tags at once | Enforce `--on @canary` followed by automated HTTP probe before `@app,@edge` |
| `ops-01` locked out of `gw-01` | SSH hangs after `colmena apply` | `wg0` or `nftables` change broke the management path | Test firewall/VPN changes with `colmena apply test` or out-of-band serial console |
| Unrecoverable Restic repo | `Fatal: wrong password or no key found` | Restic password existed only inside `db-01`'s lost disk | Encrypt SOPS secrets for `*ops_admin` and test restore quarterly |
