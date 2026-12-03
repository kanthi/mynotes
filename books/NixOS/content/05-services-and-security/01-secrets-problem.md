---
title: The secrets problem
---

# The secrets problem

NixOS configurations are pure functions that evaluate into derivations and populate `/nix/store`. That architecture makes system builds reproducible and atomic, but it creates a hard constraint for credentials: **anything placed into a Nix expression or copied into `/nix/store` is readable by every local user and every machine that shares the binary cache**. Understanding why the Nix store leaks secrets—and where the boundary between build-time configuration and runtime secret injection lies—is the foundation for every secrets tool on NixOS.

## Why `/nix/store` is never private

Every file referenced by a Nix expression (via `./secret.key`, `builtins.readFile`, `pkgs.writeText`, or `environment.etc."foo".text`) is copied into `/nix/store/<hash>-<name>` during evaluation or build. The Nix store violates every requirement of secret storage:

1. **World-readable permissions**: Files in `/nix/store` are created with mode `0444` (or `0555` for executables), owned by `root:root`. Any unprivileged local user or compromised daemon on the host can run `cat /nix/store/*-db-password`.
2. **Plaintext in `.drv` files**: Even if a build script writes a secret to a restricted output directory, any string passed through derivation attributes (such as `env` or `buildCommand`) is written in plaintext into `/nix/store/<hash>.drv`, which is also world-readable.
3. **Propagation to builders and caches**: Building a configuration with a remote builder (`nix.buildMachines`) or pushing closures to a binary cache (Harmonia, Attic, Cachix, S3) uploads every referenced store path over the network.
4. **Long-lived generations**: Old NixOS generations remain in `/nix/var/nix/profiles/` until `nix-collect-garbage` runs, keeping rotated credentials on disk for weeks or months.
5. **Git history exposure**: Committing plaintext credentials to the flake repository exposes them to anyone with read access to Git history, even after a later commit deletes the file.

> [!CAUTION]
> Never use `pkgs.writeText`, `environment.etc.<name>.text`, or `systemd.services.<name>.environment` to pass passwords, API tokens, or private keys. All three embed the secret directly into `/nix/store`.

## The two-phase boundary: store vs. runtime

Because `/nix/store` cannot hold plaintext secrets, NixOS separates **public configuration** (which lives in `/nix/store`) from **decrypted secret material** (which is injected outside `/nix/store` at activation or service start):

| Phase | Location | Contents | Permissions |
| :--- | :--- | :--- | :--- |
| **Build / Evaluation** | `/nix/store/...` | Encrypted blobs (`secrets.yaml`, `db.age`), public keys, systemd unit definitions | `0444` (world-readable) |
| **Activation / Boot** | `/run/secrets/...` (`tmpfs`) | Decrypted plaintext files, owned by the target service UID | `0400` (`serviceUser:root`) |
| **Service Start** | `/run/credentials/<unit>/...` | `systemd` `LoadCredential=` mounts passed privately to the unit | `0400` (private mount) |

In this model, `/nix/store` only ever contains **ciphertext** (encrypted with `age`, `sops`, or GPG) plus the **path** where the secret will exist at runtime (for example, `/run/secrets/postgres_password`).

## How services consume secrets safely

Once a secret is decrypted to disk in `/run/secrets` (which resides on `tmpfs` in RAM, never persisted unencrypted to the root filesystem), services must read it without leaking it into process arguments or environment variables.

### 1. File-path options (`*File` / `*Path`)

Well-behaved NixOS modules expose options suffixed with `File` or `Path` instead of inline strings:

```nix
{
  services.postgresql = {
    enable = true;
    # Passes a runtime path, not a Nix store path or inline string
    initialScript = "/run/secrets/pg-init.sql";
  };

  services.caddy.virtualHosts."app.example.com".extraConfig = ''
    reverse_proxy 127.0.0.1:8080
  '';
}
```

### 2. `systemd` `LoadCredential=`

When a service reads credentials from a file or environment, `systemd`'s `LoadCredential=` is safer than `EnvironmentFile=`. `LoadCredential=` copies the secret into a private per-unit `tmpfs` mount at `$CREDENTIALS_DIRECTORY/<id>` that is only visible inside that unit's mount namespace—even if the unit runs with `DynamicUser=true` and has no stable UID at activation time:

```nix
{
  systemd.services.my-api = {
    serviceConfig = {
      DynamicUser = true;
      LoadCredential = [
        "api_token:/run/secrets/my_api_token"
      ];
      ExecStart = "${pkgs.my-api}/bin/my-api --token-file=\${CREDENTIALS_DIRECTORY}/api_token";
    };
  };
}
```

Using `LoadCredential=` avoids a classic race and permission problem: `DynamicUser=true` allocates an ephemeral UID on every start, so static `chown` during activation cannot grant it access to a `0400` file. `systemd` reads `/run/secrets/my_api_token` as `root` and exposes it to the dynamic user inside `$CREDENTIALS_DIRECTORY`.

### 3. Avoiding `Environment=` and CLI flags

Avoid passing secrets via:
- **Command-line flags** (`--password=...`): Visible to every local user in `/proc/<pid>/cmdline` and `ps aux`.
- **`systemd` `Environment=`**: Embedded into the unit file inside `/nix/store` and visible via `systemctl show`.
- **`EnvironmentFile=` (when avoidable)**: Better than `Environment=`, because the file lives outside `/nix/store`, but `/proc/<pid>/environ` can still leak variables to child processes or crash dumps. Prefer `LoadCredential=` or native `--token-file` flags whenever the application supports them.

## Common threat models and solutions

1. **GitOps / Flake-in-Git deployments (`sops-nix`, `agenix`)**: Secrets are encrypted in Git using recipients' public keys (for example, each server's SSH Ed25519 host key converted to `age`, plus operator YubiKey/age keys). At boot or `nixos-rebuild switch`, an activation script decrypts them into `/run/secrets` using the host's private key in `/etc/ssh/ssh_host_ed25519_key`.
2. **Ephemeral / Impermanent root filesystems**: If `/` is wiped on every boot (`tmpfs` or ZFS rollback), the host's decryption key (`/etc/ssh/ssh_host_ed25519_key`) must live on a persistent volume (such as `/persist/etc/ssh/`) and be available before activation runs—or be sealed to the host's TPM2 via `systemd-creds`.
3. **Zero-static-secrets fleets (Vault / OpenBao)**: The host authenticates to a central secrets manager using a short-lived identity (OIDC, AppRole, or SPIFFE) and fetches dynamic database or TLS credentials into memory without storing any encrypted secrets in Git.

## Common failure modes

- **Decryption key missing during early boot or impermanence**: If `/etc/ssh/ssh_host_ed25519_key` is generated *after* activation or resides on an unmounted `/persist` partition during stage 2, `sops-nix` or `agenix` fails to decrypt `/run/secrets`, causing dependent services to crash-loop. Ensure persistent host keys are mounted with `neededForBoot = true;`.
- **Service starts before secrets are decrypted**: Custom systemd units that read `/run/secrets/*` without ordering after the secrets activation or target (`sops-nix.service` / `agenix.service`) can race at boot and read `ENOENT`. Use `LoadCredential=` or explicit `After=`/`Requires=` dependencies.
- **Accidental `nix store` capture via string interpolation**: Writing `builtins.readFile config.sops.secrets.token.path` at evaluation time fails in pure flakes—and in `--impure` mode, silently copies the live host's decrypted secret straight into `/nix/store`! Never pass a runtime secret path to `builtins.readFile` or `builtins.path`.

## Related chapters

- [sops-nix](02-sops-nix.md) for structured YAML/JSON secret encryption in NixOS.
- [agenix](03-agenix.md) for lightweight per-file `age` secret management.
- [Secrets: sops-nix vs agenix](03b-secrets-sops-vs-agenix.md) for comparing the two static GitOps approaches.
- [Vault integration](03c-vault-integration.md) for dynamic, lease-rotated secrets.
