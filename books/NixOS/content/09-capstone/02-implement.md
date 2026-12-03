---
title: 'Capstone: implement'
---

# Capstone: implement

Wiring secrets management and a TLS-terminating reverse proxy converts a bare host skeleton into a working application node. Because Nix evaluates flake inputs into the world-readable `/nix/store`, every credential, API token, and private key must remain encrypted in git and decrypt only into memory-backed `tmpfs` (`/run/secrets/`) during system activation.

## Key custody and sops-nix architecture

Under `sops-nix`, secrets are encrypted at rest with `age` public keys: one or more operator keys (held offline or on hardware tokens) and one host key per target machine. Converting the target host's Ed25519 SSH host key (`/etc/ssh/ssh_host_ed25519_key.pub`) into an `age` recipient via `ssh-to-age` avoids provisioning a separate keypair during initial bootstrap.

```bash
# Retrieve the target host's SSH public key and convert it to an age recipient
ssh-keyscan -t ed25519 10.77.0.20 2>/dev/null | nix run nixpkgs#ssh-to-age
```

Create `.sops.yaml` at the repository root to bind file paths to recipient key groups:

```yaml
# .sops.yaml
keys:
  - &operator_workstation age1ql3z7hjy54pw3hyww5ayyfg7zqgvc7w3j2elw8zmrj2kg5sfn9aqmcac8p
  - &nix_target_01 age1yub4e6k9m3x7v2p8q4r5t6w1z0a9s8d7f6g5h4j3k2l1m0n9p8q7r6s5t4
creation_rules:
  - path_regex: secrets/nix-target-01\.yaml$
    key_groups:
      - age:
          - *operator_workstation
          - *nix_target_01
```

Encrypt the target secrets file using `sops`. Never commit an unencrypted `.env` or `.yaml` file; verify ciphertext headers (`sops:` metadata block) before staging.

```bash
mkdir -p secrets
nix run nixpkgs#sops -- secrets/nix-target-01.yaml
```

> [!CAUTION]
> If a plaintext secret is staged in git and evaluated even once with `nix build` or `nixos-rebuild`, its contents are copied into `/nix/store` and remain readable by any local user until `nix-collect-garbage` deletes that path. Rotate any secret that ever touches `/nix/store` immediately.

## Binding secrets to system services

Configure `sops-nix` on `nix-target-01` to decrypt secrets using the host's SSH Ed25519 key and assign least-privilege ownership so only the consuming service user can read the decrypted file in `/run/secrets/`. For deeper comparisons between `sops-nix` and `agenix`, see [Secrets: sops-nix vs agenix](../05-services-and-security/03b-secrets-sops-vs-agenix.md).

```nix
# modules/nixos/capstone-app.nix
{ config, pkgs, lib, ... }:
let
  cfg = config.services.capstoneApp;
in
{
  options.services.capstoneApp = {
    enable = lib.mkEnableOption "Capstone application service and secret binding";
    port = lib.mkOption {
      type = lib.types.port;
      default = 8080;
    };
    domain = lib.mkOption {
      type = lib.types.str;
      default = "app.lab.internal";
    };
  };

  config = lib.mkIf cfg.enable {
    sops = {
      defaultSopsFile = ../../secrets/nix-target-01.yaml;
      age.sshKeyPaths = [ "/etc/ssh/ssh_host_ed25519_key" ];

      secrets.app_api_token = {
        owner = "capstone";
        group = "capstone";
        mode = "0400";
      };
    };

    users.users.capstone = {
      isSystemUser = true;
      group = "capstone";
    };
    users.groups.capstone = { };

    systemd.services.capstone-app = {
      description = "Capstone backend service";
      wantedBy = [ "multi-user.target" ];
      after = [ "network-online.target" "sops-nix.service" ];
      wants = [ "network-online.target" ];

      serviceConfig = {
        User = "capstone";
        Group = "capstone";
        LoadCredential = "api_token:${config.sops.secrets.app_api_token.path}";
        ExecStart = pkgs.writeShellScript "capstone-app-start" ''
          set -euo pipefail
          TOKEN="$(cat "$CREDENTIALS_DIRECTORY/api_token")"
          exec ${pkgs.python3}/bin/python3 -m http.server ${toString cfg.port} \
            --bind 127.0.0.1
        '';
        Restart = "on-failure";
        RestartSec = "5s";
        NoNewPrivileges = true;
        PrivateTmp = true;
        ProtectSystem = "strict";
        ProtectHome = true;
      };
    };
  };
}
```

Using systemd's `LoadCredential` copies `/run/secrets/app_api_token` into a private, per-service `tmpfs` directory (`$CREDENTIALS_DIRECTORY`) readable only by the running unit. This prevents token leakage via `/proc/<pid>/environ` or world-readable environment files.

## Reverse proxy front door and TLS modes

Expose the backend exclusively through a local reverse proxy bound to `0.0.0.0:80` and `0.0.0.0:443` while keeping the application bound to `127.0.0.1:8080`. Caddy provides automatic ACME TLS for public domains and an internal CA (`tls internal`) for isolated lab networks without external DNS.

```nix
# modules/nixos/front-door.nix
{ config, lib, ... }:
let
  cfg = config.services.capstoneApp;
in
{
  config = lib.mkIf cfg.enable {
    services.caddy = {
      enable = true;
      virtualHosts.${cfg.domain} = {
        extraConfig = ''
          tls internal
          handle /healthz {
            respond "ok" 200
          }
          handle {
            reverse_proxy 127.0.0.1:${toString cfg.port}
          }
        '';
      };
    };

    networking.firewall.allowedTCPPorts = [ 80 443 ];
  };
}
```

> [!NOTE]
> In isolated KVM labs without public DNS, `tls internal` instructs Caddy to mint a local root CA and leaf certificate automatically. Document this choice in `docs/TLS.md` alongside the production ACME (`email` + DNS-01 or HTTP-01) switchover procedure so no one mistakes lab self-signed certs for public PKI.

### Verifying zero store leakage and front door health

After deploying or testing in a VM, verify three invariants and save the proof logs under `~/lab/nixos/capstone/implement/`:

```bash
# 1. Confirm no plaintext secret string appears in the evaluated derivation or store closure
nix path-info -r .#nixosConfigurations.nix-target-01.config.system.build.toplevel \
  | xargs grep -l "SUPER_SECRET_TOKEN_VALUE" 2>/dev/null || echo "PASS: zero store leakage"

# 2. Verify systemd credential and secret file permissions on nix-target-01
ssh ops@10.77.0.20 "sudo ls -la /run/secrets/app_api_token"

# 3. Probe the reverse proxy front door from the operator workstation
curl -k --resolve app.lab.internal:443:10.77.0.20 https://app.lab.internal/healthz \
  | tee ~/lab/nixos/capstone/implement/healthz.log
```

## Documenting secrets and TLS boundaries

Update `docs/SECRETS.md` and `docs/TLS.md` immediately after the probe passes:

- **`docs/SECRETS.md`**: List every `.sops.yaml` key alias, where offline operator keys are backed up, how to re-encrypt after host key rotation (`sops updatekeys secrets/*.yaml`), and the exact `/run/secrets/` paths consumed by services.
- **`docs/TLS.md`**: Record the active TLS mode (`tls internal` vs ACME), firewall ports (`80`, `443`), and how to trust Caddy's local root certificate on operator workstations when testing HTTPS without `-k`.

## Secret and proxy failure modes

| Failure symptom | Underlying cause | Fix |
| :--- | :--- | :--- |
| `sops-nix` activation fails with `no key could decrypt` | Target host's `/etc/ssh/ssh_host_ed25519_key` does not match `.sops.yaml` | Scan live host key with `ssh-to-age`, update `.sops.yaml`, run `sops updatekeys` |
| Service fails with `Permission denied` on `/run/secrets/...` | Secret `owner` defaults to `root` instead of service user | Set `owner = "capstone";` or use systemd `LoadCredential` |
| `curl` returns `502 Bad Gateway` from Caddy | Backend bound to wrong port or crashed during startup | Inspect `journalctl -u capstone-app -n 50` and verify `ss -tlnp` shows `127.0.0.1:8080` |
| `curl` times out on port `443` | `networking.firewall.allowedTCPPorts` missing `443` or bridge firewall drops packet | Open `80`/`443` in `front-door.nix` and check `nft list ruleset` |

With encrypted secrets and the reverse-proxy front door verified, move to [Harden and document](03-harden-and-document.md) to automate remote deployment and continuous integration.
