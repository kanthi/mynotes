---
title: Distributed Application Stack and Secrets
---

# Distributed Application Stack and Secrets

A distributed NixOS stack separates public ingress, stateless compute, and stateful persistence across distinct trust boundaries while keeping every secret byte out of `/nix/store` and Git. In the `desk` fleet introduced in [Production Architecture and Threat Model](01-enterprise-architecture-and-threat-model.md), `gw-01` (`10.100.0.1`) terminates TLS with Caddy, `app-01` and `app-02` (`10.100.0.11`, `10.100.0.12`) run `desk-api` on ephemeral `tmpfs` roots, and `db-01` (`10.100.0.21`) serves PostgreSQL exclusively over the `wg0` interface configured in [Hardened Networking and WireGuard Mesh](03-hardened-network-and-vpn-mesh.md).

## Secret Lifecycle Without Store Leakage

Every expression evaluated in Nix writes its inputs and build outputs into `/nix/store`, which is world-readable (`0555` / `0444`) by design. Placing an API token, database password, or WireGuard private key inside a `.nix` string literal copies that secret into the store and exposes it to any local user or remote binary cache.

`sops-nix` solves this by committing age-encrypted YAML or JSON files to Git and decrypting them at system activation time into a `ramfs`/`tmpfs` mount under `/run/secrets/`.

### Host Key Derivation and `.sops.yaml`

Each host derives an `age` recipient from its SSH Ed25519 host key using `ssh-to-age`. On `ops-01`, convert each host's public key and maintain `.sops.yaml` at the flake root:

```bash
# Run from ops-01 to derive age recipients from host SSH public keys
ssh-keyscan -t ed25519 10.100.0.11 10.100.0.12 10.100.0.21 | ssh-to-age
```

```yaml
# .sops.yaml
keys:
  - &ops_admin age1ql3z7hjy54pw3hyww5ayyfg7zqgvc7w3j2elw8zmrj2kg5sfn9aqmcac8p
  - &app_01 age1yubikey00000000000000000000000000000000000000000000000001
  - &app_02 age1yubikey00000000000000000000000000000000000000000000000002
  - &db_01 age1yubikey00000000000000000000000000000000000000000000000003
creation_rules:
  - path_regex: secrets/app\.yaml$
    key_groups:
      - age:
          - *ops_admin
          - *app_01
          - *app_02
  - path_regex: secrets/db\.yaml$
    key_groups:
      - age:
          - *ops_admin
          - *db_01
```

> [!IMPORTANT]
> On ephemeral nodes (`app-01`, `app-02`) whose root filesystem is `tmpfs`, the SSH host key must live on a small persistent mount (such as `/persist/etc/ssh/ssh_host_ed25519_key`) or be injected via cloud-init/TPM2. If the host key regenerates on reboot, `sops-nix` cannot decrypt `/run/secrets/` on boot.

### Rendering `sops.templates` for Runtime Consumption

Rather than storing an entire `DATABASE_URL` in SOPS and duplicating hostnames across files, store only the raw password in `secrets/app.yaml` and assemble the connection string with `sops.templates`:

```nix
# modules/secrets-app.nix
{ config, ... }:
{
  sops.defaultSopsFile = ../secrets/app.yaml;
  sops.age.sshKeyPaths = [ "/persist/etc/ssh/ssh_host_ed25519_key" ];

  sops.secrets."db/desk_api_password" = { };
  sops.secrets."wireguard/private" = {
    owner = "systemd-network";
    mode = "0400";
  };

  sops.templates."desk-api.env" = {
    content = ''
      DATABASE_URL=postgres://desk_api:${config.sops.placeholder."db/desk_api_password"}@10.100.0.21:5432/desk?sslmode=require
      LISTEN_ADDR=10.100.0.11:8080
    '';
    mode = "0400";
    restartUnits = [ "desk-api.service" ];
  };
}
```

`sops.placeholder` emits a deterministic placeholder token during Nix evaluation, and `sops-nix` substitutes the decrypted secret during Stage 2 activation before `desk-api.service` reads `/run/secrets/rendered/desk-api.env`.

## Stateless Application Tier (`app-01`, `app-02`)

Application nodes run `desk-api` under `systemd` with `DynamicUser = true`. Because `DynamicUser` allocates an ephemeral UID/GID on every service start, setting `owner = "desk-api"` on a `sops.secrets` entry fails (`chown: invalid user: desk-api`). Instead, pass the rendered environment file via `LoadCredential` or `EnvironmentFile` (read by PID 1 as `root` before dropping privileges to the dynamic user).

```nix
# modules/desk-api.nix
{ config, pkgs, lib, ... }:
let
  cfg = config.services.deskApi;
in
{
  options.services.deskApi = {
    enable = lib.mkEnableOption "desk-api application service";
    listenIp = lib.mkOption {
      type = lib.types.str;
      description = "WireGuard IP to bind for internal HTTP traffic.";
    };
  };

  config = lib.mkIf cfg.enable {
    systemd.services.desk-api = {
      description = "Desk API Service";
      wantedBy = [ "multi-user.target" ];
      after = [ "network-online.target" "wireguard-wg0.service" "sops-nix.service" ];
      wants = [ "network-online.target" "wireguard-wg0.service" ];

      serviceConfig = {
        ExecStart = "${pkgs.desk-api}/bin/desk-api --bind ${cfg.listenIp}:8080";
        DynamicUser = true;
        LoadCredential = [
          "db_env:${config.sops.templates."desk-api.env".path}"
        ];
        Environment = [ "CREDENTIALS_DIRECTORY=%d" ];

        # Filesystem and privilege confinement
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        PrivateDevices = true;
        ProtectKernelTunables = true;
        ProtectKernelModules = true;
        ProtectControlGroups = true;
        NoNewPrivileges = true;
        MemoryDenyWriteExecute = true;
        LockPersonality = true;
        RestrictRealtime = true;
        RestrictSUIDSGID = true;

        # Network and syscall filtering
        RestrictAddressFamilies = [ "AF_INET" "AF_INET6" "AF_UNIX" ];
        SystemCallArchitectures = "native";
        SystemCallFilter = [ "@system-service" "~@privileged" "~@resources" ];

        Restart = "on-failure";
        RestartSec = "3s";
      };
    };

    networking.firewall.interfaces.wg0.allowedTCPPorts = [ 8080 ];
  };
}
```

> [!TIP]
> Prefer `LoadCredential` over `EnvironmentFile` whenever the application supports reading files from `$CREDENTIALS_DIRECTORY`. `EnvironmentFile` injects secrets into `/proc/<pid>/environ`, whereas `LoadCredential` mounts a private `tmpfs` directory readable only by the service's ephemeral UID.

## Stateful PostgreSQL Tier (`db-01`)

`db-01` binds PostgreSQL strictly to `10.100.0.21` on `wg0`, enforces TLS and `scram-sha-256` authentication, and avoids storing database passwords in the Nix store by provisioning the role password from `/run/secrets/` via a one-shot `systemd` unit.

```nix
# hosts/db-01.nix
{ config, pkgs, ... }:
{
  imports = [
    ../modules/base-system.nix
    ../modules/wireguard-mesh.nix
  ];

  cluster.nodeIp = "10.100.0.21/24";

  sops.defaultSopsFile = ../secrets/db.yaml;
  sops.age.sshKeyPaths = [ "/persist/etc/ssh/ssh_host_ed25519_key" ];
  sops.secrets."postgres/desk_api_password" = {
    owner = "postgres";
    mode = "0400";
  };

  services.postgresql = {
    enable = true;
    package = pkgs.postgresql_17;
    dataDir = "/persist/postgresql/17";
    enableTCPIP = true;

    settings = {
      listen_addresses = "10.100.0.21";
      port = 5432;
      password_encryption = "scram-sha-256";
      ssl = true;
      ssl_cert_file = "/persist/postgresql/certs/server.crt";
      ssl_key_file = "/persist/postgresql/certs/server.key";
      max_connections = 100;
      shared_buffers = "2GB";
    };

    ensureDatabases = [ "desk" ];
    ensureUsers = [
      {
        name = "desk_api";
        ensureDBOwnership = true;
      }
    ];

    authentication = pkgs.lib.mkOverride 10 ''
      local all postgres peer
      hostssl desk desk_api 10.100.0.11/32 scram-sha-256
      hostssl desk desk_api 10.100.0.12/32 scram-sha-256
      host all all 0.0.0.0/0 reject
    '';
  };

  systemd.services.postgresql-set-passwords = {
    description = "Sync PostgreSQL role passwords from sops-nix";
    after = [ "postgresql.service" "sops-nix.service" ];
    requires = [ "postgresql.service" ];
    wantedBy = [ "multi-user.target" ];
    serviceConfig = {
      Type = "oneshot";
      User = "postgres";
      ExecStart = pkgs.writeShellScript "set-pg-passwords" ''
        set -euo pipefail
        PASS=$(< "${config.sops.secrets."postgres/desk_api_password".path}")
        ${config.services.postgresql.package}/bin/psql -v ON_ERROR_STOP=1 \
          -v pass="$PASS" \
          -c "ALTER ROLE desk_api WITH PASSWORD :'pass';"
      '';
    };
  };

  networking.firewall.interfaces.wg0.allowedTCPPorts = [ 5432 ];
}
```

Using `psql -v pass="$PASS"` with `:'pass'` lets `psql` safely quote the password literal without exposing it to shell interpolation bugs.

## Edge Ingress and Active Health Checks (`gw-01`)

`gw-01` terminates public HTTPS on ports `80`/`443` and load-balances across `app-01` and `app-02` over `wg0`. Caddy handles ACME certificate issuance, HTTP/3, and active upstream health checks:

```nix
# hosts/gw-01.nix
{ ... }:
{
  imports = [
    ../modules/base-system.nix
    ../modules/wireguard-mesh.nix
  ];

  cluster.nodeIp = "10.100.0.1/24";

  services.caddy = {
    enable = true;
    email = "ops@example.com";
    virtualHosts."api.desk.example.com".extraConfig = ''
      encode zstd gzip

      header {
        Strict-Transport-Security "max-age=31536000; includeSubDomains"
        X-Content-Type-Options "nosniff"
        -Server
      }

      reverse_proxy 10.100.0.11:8080 10.100.0.12:8080 {
        lb_policy least_conn
        health_uri /healthz
        health_interval 5s
        health_timeout 2s
        fail_duration 15s
      }
    '';
  };

  networking.firewall.allowedTCPPorts = [ 80 443 ];
  networking.firewall.allowedUDPPorts = [ 443 51820 ];
}
```

## Verification and Failure-Mode Analysis

Validate the end-to-end service wiring from `ops-01` and the individual hosts:

```bash
# On db-01: confirm PostgreSQL listens only on wg0, not 0.0.0.0
ss -tlnp | grep 5432

# On app-01: verify sops-nix rendered the template and DynamicUser cannot read other units' secrets
systemctl status sops-nix.service desk-api.service
ls -la /run/secrets/rendered/

# On gw-01: test upstream reachability and Caddy health status
curl -fsS https://api.desk.example.com/healthz
```

Common production failure modes in this stack and their fixes:

| Failure Mode | Root Cause | Mitigation |
|---|---|---|
| `desk-api` fails on boot with `bind: cannot assign requested address` | `desk-api.service` starts before `wg0` has its `10.100.0.11` address | Add `after = [ "wireguard-wg0.service" ]` and `wants = [ "wireguard-wg0.service" ]` |
| `sops-nix` decryption fails after reboot on `app-01` | Ephemeral `tmpfs` regenerated `/etc/ssh/ssh_host_ed25519_key` | Persist the SSH host key on `/persist/etc/ssh/` and point `sops.age.sshKeyPaths` there |
| `desk-api` keeps using rotated DB password | `sops.templates` updated the file, but `desk-api` was not restarted | Set `restartUnits = [ "desk-api.service" ]` on the `sops.templates` definition |
| `postgresql.service` fails to bind `10.100.0.21` | `postgresql.service` started before `wireguard-wg0.service` assigned `10.100.0.21` | Order `systemd.services.postgresql.after = [ "wireguard-wg0.service" ]` |
| `psql` rejects `app-01` with `no pg_hba.conf entry` | `authentication` used `host` instead of `hostssl` or wrong `/32` CIDR | Match `sslmode=require` with `hostssl` and exact WireGuard `/32` peer IPs |

> [!WARNING]
> Never set `services.postgresql.authentication` without `lib.mkOverride 10` (or `lib.mkForce`) when restricting access. NixOS merges default `pg_hba.conf` rules if priority is not overridden, which can leave unintended local or trust entries active.
