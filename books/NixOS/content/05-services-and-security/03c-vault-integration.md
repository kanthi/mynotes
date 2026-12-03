---
title: HashiCorp Vault Integration
---

# HashiCorp Vault Integration

Static secrets encrypted with `sops-nix` or `agenix` share a fundamental operational limit: rotating a credential requires committing to Git and running `nixos-rebuild` across every host that consumes it. HashiCorp Vault replaces static, long-lived secrets with **dynamic, lease-bound credentials**—short-lived PostgreSQL roles, ephemeral TLS certificates, and centralized audit trails—fetched at runtime by the host without rebuilding the NixOS closure.

## The Bootstrap Problem: Static Root, Dynamic Leaves

A NixOS host still needs an initial identity to authenticate to Vault before it can request dynamic secrets. Avoid baking long-lived Vault root or AppRole tokens into `/nix/store`. Instead, pair a static secret manager ([sops-nix](02-sops-nix.md) or [agenix](03-agenix.md)) with Vault's **AppRole** (or cloud IAM / OIDC / TPM attestation) to bootstrap authentication:

1. **Static Bootstrap:** `sops-nix` or `agenix` decrypts the host's AppRole `role_id` and `secret_id` into `/run/secrets/vault/` (`tmpfs`).
2. **Dynamic Exchange:** `vault-agent` reads those bootstrap files, authenticates to Vault, obtains a short-lived client token, and continuously renews it in memory.
3. **Runtime Rendering:** `vault-agent` templates dynamic database credentials and PKI certificates into `/run/vault/` (`tmpfs`) and triggers `systemctl reload` on dependent services when leases rotate.

> [!IMPORTANT]
> Never store a Vault `VAULT_TOKEN` in `environment.variables` or `/etc/vault.d/token` inside `/nix/store`. Every user and process on the host can read `/nix/store` and `/proc/*/environ` if permissions are not strictly isolated.

## Configuring Vault Agent on NixOS

NixOS does not require custom wrapper scripts to run Vault Agent; declare a dedicated `vault-agent` systemd unit (or configure `services.vault-agent` if using `nixpkgs` module options) with strict `tmpfs` output under `/run/vault`:

```nix
{ config, pkgs, ... }:
let
  vaultAgentConfig = pkgs.writeText "vault-agent.hcl" ''
    pid_file = "/run/vault/agent.pid"

    vault {
      address = "https://vault.internal.example.com:8200"
    }

    auto_auth {
      method "approle" {
        mount_path = "auth/approle"
        config = {
          role_id_file_path                   = "${config.sops.secrets."vault/role_id".path}"
          secret_id_file_path                 = "${config.sops.secrets."vault/secret_id".path}"
          remove_secret_id_file_after_reading = false
        }
      }

      sink "file" {
        config = {
          path = "/run/vault/token"
          mode = 0400
        }
      }
    }

    cache {
      use_auto_auth_token = true
    }

    template {
      source      = "${pkgs.writeText "db-creds.ctmpl" ''
        {{- with secret "database/creds/app-readwrite" -}}
        DATABASE_URL=postgres://{{ .Data.username }}:{{ .Data.password }}@db01.internal:5432/app?sslmode=require
        {{- end -}}
      ''}"
      destination = "/run/vault/app-db.env"
      perms       = "0400"
      exec = {
        command = [ "${pkgs.systemd}/bin/systemctl" "reload-or-restart" "myapp.service" ]
      }
    }
  '';
in
{
  sops.secrets."vault/role_id" = { mode = "0400"; };
  sops.secrets."vault/secret_id" = { mode = "0400"; };

  systemd.services.vault-agent = {
    description = "HashiCorp Vault Agent";
    after = [ "network-online.target" "sops-nix.service" ];
    wants = [ "network-online.target" ];
    wantedBy = [ "multi-user.target" ];

    serviceConfig = {
      ExecStart = "${pkgs.vault-bin}/bin/vault agent -config=${vaultAgentConfig}";
      Restart = "always";
      RestartSec = "5s";
      RuntimeDirectory = "vault";
      RuntimeDirectoryMode = "0750";
    };
  };
}
```

> [!NOTE]
> `pkgs.vault-bin` (or `pkgs.vault` depending on license policy in `nixpkgs`) provides the official binary. When `exec.command` runs `systemctl reload-or-restart`, either keep `vault-agent` running as `root` or grant a narrow polkit rule if running as an unprivileged `vault-agent` user.

## Dynamic Secrets Workflows

### Dynamic PostgreSQL Credentials

Configure Vault's `database` secrets engine on the server side so each host receives unique, time-bounded credentials (`ttl=1h`, `max_ttl=24h`). When `vault-agent` reaches 2/3 of the lease TTL, it requests a fresh username/password pair, atomically rewrites `/run/vault/app-db.env`, and reloads `myapp.service`. Compromising one host only exposes a temporary role that Vault automatically drops from PostgreSQL when the lease expires.

### Short-Lived PKI Certificates for Internal mTLS

Instead of managing static internal TLS keys in Git, mount Vault's `pki_int` engine and render leaf certificates directly into `/run/vault/tls/`:

```hcl
template {
  contents = <<EOH
{{- with pkiCert "pki_int/issue/internal-service" "common_name=edge01.internal" "ttl=24h" -}}
{{ .Cert }}
{{ .CA }}
{{- .Key | writeToFile "/run/vault/tls/edge01.key" "nginx" "nginx" "0400" -}}
{{- end -}}
EOH
  destination = "/run/vault/tls/edge01.crt"
  perms       = "0444"
  exec = {
    command = [ "systemctl", "reload", "nginx.service" ]
  }
}
```

With a `24h` TTL, `vault-agent` rotates both the private key and certificate every ~16 hours without human intervention or `nixos-rebuild`.

## Ordering Dependent Services

If `myapp.service` starts before `vault-agent` writes `/run/vault/app-db.env`, `myapp` will fail with a missing `EnvironmentFile` error. Enforce ordering and wait for the rendered file in `systemd`:

```nix
systemd.services.myapp = {
  after = [ "vault-agent.service" ];
  requires = [ "vault-agent.service" ];
  unitConfig = {
    # Wait until vault-agent has rendered the initial secret file
    ConditionPathExists = "/run/vault/app-db.env";
  };
  serviceConfig = {
    EnvironmentFile = "/run/vault/app-db.env";
    Restart = "on-failure";
    RestartSec = "3s";
  };
};
```

> [!WARNING]
> `ConditionPathExists` skips starting the unit if the file does not exist yet—it does not block and wait. For services that must block until Vault Agent finishes its first render, use `ExecStartPre=${pkgs.bash}/bin/bash -c 'until [ -s /run/vault/app-db.env ]; do sleep 1; done'` (with a bounded timeout) or configure `vault-agent` with `exit_after_auth = true` in a oneshot pre-start unit before starting the persistent agent.

## Failure Modes and Resilience

| Failure Mode | Impact | Mitigation |
| :--- | :--- | :--- |
| **Vault server sealed or unreachable at boot** | `vault-agent` cannot authenticate; `/run/vault/*` files remain empty | Configure `Restart = "always"` on `vault-agent`, monitor `ConditionPathExists`/healthchecks, and decouple non-Vault host services (SSH, firewall) from `vault-agent.service` |
| **`remove_secret_id_file_after_reading = true` on `tmpfs`** | After a `systemctl restart vault-agent`, `/run/secrets/vault/secret_id` is gone and re-auth fails until `sops-nix` re-runs | Keep `remove_secret_id_file_after_reading = false` when reading from `tmpfs`, or use CIDR-bound AppRole `secret_id`s with `secret_id_num_uses = 0` |
| **Lease expires before service reloads** | Application keeps using revoked DB password and fails queries | Ensure `exec.command` uses `reload` (if the app re-reads env/config on `SIGHUP`) or `restart` (if the app only reads env vars at process startup) |
| **Ownership mismatch on `/run/vault/`** | `vault-agent` writes `0400 root:root`, blocking unprivileged app user | Set `perms = "0440"` and `group` on the template, or use `LoadCredential` in the consuming systemd unit |
| **Clock skew on bare-metal hosts** | TLS certificate validation or JWT/OIDC token `nbf`/`exp` checks fail against Vault | Enable `services.chrony.enable = true` (or `systemd-timesyncd`) and order `vault-agent.service` after `time-sync.target` |
