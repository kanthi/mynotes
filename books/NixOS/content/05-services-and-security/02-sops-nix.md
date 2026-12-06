---
title: sops-nix
---

# sops-nix

Secrets committed directly to a Nix flake end up world-readable in `/nix/store` as soon as the flake is evaluated. `sops-nix` solves this by keeping only **SOPS-encrypted** files in Git and `/nix/store`, then decrypting them at boot or activation time into a `ramfs`/`tmpfs` mount under `/run/secrets` with strict POSIX ownership and permissions.

![sops-nix encryption from developer workstation through Git and /nix/store to runtime tmpfs decryption in /run/secrets](../../images/nix-sops-flow.svg)

## Architecture and Trust Boundaries

Every secret managed by `sops-nix` passes through three distinct phases:

1. **Authoring (Workstation):** The operator encrypts a YAML, JSON, dotenv, or binary file using `sops` and a `.sops.yaml` policy that lists both operator keys (for editing) and target host keys (for runtime decryption).
2. **Evaluation (Build Time):** Nix copies the encrypted ciphertext file into `/nix/store/<hash>-secrets.yaml`. Nix never sees the plaintext; `sops-nix` generates an activation manifest mapping secret names to target paths, owners, and modes.
3. **Activation (Runtime):** During system activation (`sops-install-secrets`), the target host uses its local private key—typically its SSH Ed25519 host key converted in memory to an `age` identity, or a dedicated `/var/lib/sops-nix/key.txt`—to decrypt each secret into `/run/secrets` (`tmpfs`, never written to persistent disk).

> [!IMPORTANT]
> Never pass a `sops.secrets.<name>.path` through `builtins.readFile` during Nix evaluation. `builtins.readFile` forces Nix to evaluate the path at build time, either failing because `/run/secrets` does not exist in the sandbox or copying plaintext into `/nix/store`.

## Key Provisioning and `.sops.yaml`

In 2025–2026 deployments, `age` is the standard encryption backend for `sops-nix` (replacing PGP for host automation). Each NixOS host already has an Ed25519 SSH host key at `/etc/ssh/ssh_host_ed25519_key.pub`, which `ssh-to-age` converts deterministically into an `age` public key:

```bash
# On the target host or from a known_hosts / deployment inventory
ssh-keyscan -t ed25519 192.0.2.10 | ssh-to-age
```

Operators keep their own `age` keys (hardware-backed via `age-plugin-yubikey` or local `~/.config/sops/age/keys.txt`). Combine both sets of public keys in `.sops.yaml` at the root of your infrastructure repository:

```yaml
keys:
  - &admin_alice age1ql3z7hjy54pw3hyww5ayyfg7zqgvc7w3j2elw8zmrj2kg5sfn9aqmcac8p
  - &host_edge01 age1yubj0z5x8l2w9k3m4n5p6q7r8s9t0u1v2w3x4y5z6a7b8c9d0e1f2g3h4i
  - &host_db01   age1z9x8c7v6b5n4m3l2k1j0h9g8f7d6s5a4p3o2i1u0y9t8r7e6w5q4a3s2d1

creation_rules:
  - path_regex: hosts/edge01/secrets\.ya?ml$
    key_groups:
      - age:
          - *admin_alice
          - *host_edge01
  - path_regex: hosts/shared/secrets\.ya?ml$
    key_groups:
      - age:
          - *admin_alice
          - *host_edge01
          - *host_db01
```

Create and edit an encrypted file with `sops hosts/edge01/secrets.yaml`. SOPS decrypts the file into a temporary editor buffer in memory and re-encrypts the data key on save.

## Flake and Module Configuration

Add `sops-nix` to `flake.nix`, pinning its `nixpkgs` input to avoid duplicate evaluations:

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    sops-nix = {
      url = "github:Mic92/sops-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, sops-nix, ... }: {
    nixosConfigurations.edge01 = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        sops-nix.nixosModules.sops
        ./hosts/edge01/configuration.nix
      ];
    };
  };
}
```

In `hosts/edge01/configuration.nix`, configure the default encrypted file, the host's decryption key source, and individual secret definitions:

```nix
{ config, pkgs, ... }:
{
  sops = {
    defaultSopsFile = ./secrets.yaml;
    defaultSopsFormat = "yaml";

    # Derive the age identity from the host's SSH Ed25519 key
    age.sshKeyPaths = [ "/etc/ssh/ssh_host_ed25519_key" ];
    # Optional fallback if you prefer a dedicated age key file:
    # age.keyFile = "/var/lib/sops-nix/key.txt";
    # age.generateKey = true;

    secrets = {
      "postgres/replication_password" = {
        owner = "postgres";
        group = "postgres";
        mode = "0400";
        restartUnits = [ "postgresql.service" ];
      };

      "wireguard/private_key" = {
        owner = "root";
        mode = "0400";
      };

      # Available before users.service / stage-2 user creation
      "users/alice_password_hash" = {
        neededForUsers = true;
      };
    };
  };

  users.users.alice = {
    isNormalUser = true;
    extraGroups = [ "wheel" ];
    hashedPasswordFile = config.sops.secrets."users/alice_password_hash".path;
  };
}
```

### Nested Keys and Binary Blobs

By default, `sops-nix` maps `"postgres/replication_password"` to the YAML path `postgres.replication_password`. To override the lookup key or mount an entire opaque file (such as a TLS private key or WireGuard config), specify `key` or `format`:

```nix
sops.secrets."tls_key" = {
  sopsFile = ./tls.key.enc;
  format = "binary";
  owner = "nginx";
  mode = "0400";
};
```

## Rendering Configuration Files with `sops.templates`

Many applications expect a single configuration file containing both non-sensitive settings and one or more secrets (for example, a database DSN or an API token inside a TOML/ENV file). `sops.templates` renders these files at activation time into `/run/secrets-rendered/`, substituting placeholders with decrypted secret values:

```nix
{ config, ... }:
{
  sops.secrets."app/db_password" = { };
  sops.secrets."app/jwt_signing_key" = { };

  sops.templates."app.env" = {
    owner = "myapp";
    group = "myapp";
    mode = "0400";
    restartUnits = [ "myapp.service" ];
    content = ''
      DATABASE_URL=postgres://myapp:${config.sops.placeholder."app/db_password"}@127.0.0.1:5432/myapp
      JWT_SECRET=${config.sops.placeholder."app/jwt_signing_key"}
    '';
  };

  systemd.services.myapp.serviceConfig.EnvironmentFile =
    config.sops.templates."app.env".path;
}
```

During Nix evaluation, `config.sops.placeholder.<name>` evaluates to a deterministic placeholder string (`<SOPS:...:PLACEHOLDER>`). At runtime, `sops-install-secrets` replaces each placeholder with the decrypted value before writing `/run/secrets-rendered/app.env`.

> [!TIP]
> When integrating with hardened systemd services that use `DynamicUser = true`, prefer `systemd.services.<name>.serviceConfig.LoadCredential = "db_pass:${config.sops.secrets."app/db_password".path}";` over changing `owner` on the secret. `LoadCredential` lets systemd read the `root`-owned file from `/run/secrets` and pass it into the unit's private `/run/credentials/<unit>/` mount without exposing it to the host filesystem.

## Key Rotation and Fleet Operations

When adding a new host or revoking an operator's key, update `.sops.yaml` and re-encrypt all matching files:

```bash
# Re-encrypt a single file against updated .sops.yaml rules
sops updatekeys hosts/edge01/secrets.yaml

# Batch update across a repository
find hosts -name 'secrets.yaml' -exec sops updatekeys -y {} +
```

To rotate the actual secret values (not just the envelope keys), update the plaintext with `sops hosts/edge01/secrets.yaml` and deploy. Because `restartUnits` or `reloadUnits` is declared on the secret, `nixos-rebuild switch` automatically restarts or reloads affected services when the decrypted content changes.

## Home Manager Integration

For per-user secrets on workstations or multi-tenant hosts, `sops-nix` provides `sops-nix.homeManagerModules.sops`. User secrets decrypt into `$XDG_RUNTIME_DIR/secrets` (`ramfs`) using the user's `age` key (`~/.config/sops/age/keys.txt`):

```nix
{ config, ... }:
{
  sops = {
    age.keyFile = "${config.home.homeDirectory}/.config/sops/age/keys.txt";
    defaultSopsFile = ./user-secrets.yaml;
    secrets."ssh/work_key" = {
      path = "${config.home.homeDirectory}/.ssh/id_ed25519_work";
    };
  };
}
```

## Failure Modes and Diagnostics

| Symptom | Root Cause | Resolution |
| :--- | :--- | :--- |
| `failed to decrypt: no key could decrypt` | Host SSH key missing from `.sops.yaml` or `sops updatekeys` not run after adding host | Convert `/etc/ssh/ssh_host_ed25519_key.pub` with `ssh-to-age`, add to `.sops.yaml`, run `sops updatekeys`, and rebuild |
| Secrets fail on ephemeral/impermanent root | `/etc/ssh/ssh_host_ed25519_key` is on `/persist`, mounted after `sops-install-secrets` runs | Point `sops.age.sshKeyPaths` directly to `"/persist/etc/ssh/ssh_host_ed25519_key"` |
| `users.users.<name>.hashedPasswordFile` missing | Secret lacked `neededForUsers = true`, so it decrypted after `users` activation | Set `neededForUsers = true` on the password secret |
| `Permission denied` in service startup | Service runs as `DynamicUser` or non-root user while secret is `0400 root:root` | Set `owner`/`group` on the secret or use systemd `LoadCredential` |
| Plaintext leaked into `/nix/store` | `builtins.readFile` used on `sops.secrets.<name>.path` or unencrypted file imported | Remove `readFile`; pass `.path` to service options or use `sops.templates` |

To inspect decryption logs directly on a running host:

```bash
journalctl -u sops-nix.service -b --no-pager
ls -la /run/secrets /run/secrets-rendered
```

## Keep plaintext out of evaluation and the store

Nix configuration, referenced files, and derivation inputs can become store paths, which are readable by local users and may be copied to a binary cache. Do not put credentials directly in Nix expressions, generated unit environment files, or ordinary derivation inputs. With sops-nix, keep encrypted values in the repository and decrypt them on the target using a host identity that is provisioned separately; set the runtime owner, group, and mode narrowly. Test key rotation and recovery, and inspect service logs for accidental disclosure. A practical setup walkthrough is [sops-nix for a host configuration](https://michael.stapelberg.ch/posts/2025-08-24-secret-management-with-sops-nix/); an earlier [Nix secrets overview](https://bmcgee.ie/posts/2022/11/getting-nixos-to-keep-a-secret/) explains the store exposure problem.
