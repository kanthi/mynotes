---
title: Choosing between sops-nix and agenix
---

# Choosing between sops-nix and agenix

Both `sops-nix` and `agenix` enforce the core NixOS invariant: encrypted ciphertext lives in Git and `/nix/store`, while plaintext exists only in `tmpfs` under `/run/` during runtime. Selecting between them depends on secret volume, templating requirements, key-management topology, and how your team collaborates in Git.

![NixOS secrets lifecycle from encrypted Git files through /nix/store to tmpfs /run/secrets decryption](../../images/diagram-nixos-secrets-sops-agenix.svg)

## Decision Matrix

| Requirement | Recommended Tool | Why |
| :--- | :--- | :--- |
| **Injecting secrets into structured config files** (YAML, TOML, `.env`, XML) | `sops-nix` | `sops.templates` renders multi-secret files in `/run/secrets-rendered` without losing Git readability for non-secret settings |
| **Minimal cryptographic surface & zero key-name leakage** | `agenix` | `.age` files encrypt the entire payload; an attacker reading Git cannot even enumerate which service keys exist |
| **Automatic service restarts when a secret rotates** | `sops-nix` | `restartUnits` and `reloadUnits` trigger systemd restarts declaratively during activation |
| **Cloud KMS or HashiCorp Vault envelope encryption** | `sops-nix` | SOPS supports AWS KMS, GCP KMS, Azure Key Vault, and Vault Transit alongside `age` |
| **Small fleets using existing SSH host keys with zero extra tooling** | `agenix` | `secrets.nix` consumes `ssh-ed25519` public keys directly without `ssh-to-age` |
| **High-concurrency Git workflows with many independent secrets** | `agenix` | One file per secret eliminates merge conflicts when two engineers rotate different secrets simultaneously |
| **Fleet-wide master-key workflow (offline admin key, per-host derived keys)** | `agenix` + `agenix-rekey` | `agenix-rekey` generates host-specific secrets from a single master identity and rekeys automatically during flake evaluation |

## Architectural Trade-Offs

### Granularity vs. Consolidation

`sops-nix` encourages grouping related secrets into a single `secrets.yaml` per host or environment. This keeps the repository clean and makes auditing all keys for a host trivial (`grep` works on key names even when values are encrypted). However, modifying one key updates the file's MAC and ciphertext metadata, which can cause merge conflicts on active branches.

`agenix` isolates every secret into its own `.age` file. Merge conflicts only happen if two engineers edit the exact same secret. The trade-off is directory sprawl: a fleet with 40 services across 10 hosts can accumulate hundreds of `.age` files unless organized into host/environment subdirectories or automated with `agenix-rekey`.

### Templating vs. `LoadCredential`

In modern systemd-based NixOS deployments (2025–2026), many services natively read credentials from files (`passwordFile`, `environmentFile`, or systemd's `LoadCredential` / `CredentialsDirectory`). When every consumer supports file-based secret injection, `agenix`'s lack of templating is irrelevant.

When a consumer only accepts a monolithic config file (for example, an application `config.yaml` mixing 50 settings with two API keys), `sops-nix` avoids writing custom `ExecStartPre` glue scripts:

```nix
# sops-nix handles mixed public + secret configs natively
sops.templates."service-config.yaml" = {
  owner = "myservice";
  content = ''
    listen_addr: 127.0.0.1:8080
    log_level: info
    api_token: ${config.sops.placeholder."myservice/api_token"}
  '';
};
```

### Bootstrap and Key Distribution

With `agenix`, onboarding a new host only requires adding its `ssh-ed25519` public key to `secrets.nix` and running `agenix -r`. With `sops-nix`, you first convert the host key using `ssh-to-age`, add the resulting `age1...` key to `.sops.yaml`, and run `sops updatekeys`.

> [!TIP]
> If your fleet provisions hosts via `nixos-anywhere` or PXE netboot where the host SSH key does not exist yet, generate the host's `ssh_host_ed25519_key` on a trusted workstation (or inside an encrypted staging directory), add its public key to `.sops.yaml` or `secrets.nix`, and inject the private key into the target via `nixos-anywhere --extra-files` during installation.

## Migrating Between `sops-nix` and `agenix`

Because both tools expose runtime file paths via `config.sops.secrets.<name>.path` and `config.age.secrets.<name>.path`, migrating between them does not require rewriting consumer services—only changing the `.path` attribute reference.

Execute a zero-downtime migration in three steps:

1. **Dual-import:** Keep the existing module (`sops-nix` or `agenix`) enabled while adding the target module in `flake.nix`.
2. **Parallel decryption:** Encrypt the secret in the new format, declare it in the new module, and switch the consuming service's `*File` option to the new `.path` attribute.
3. **Verify and prune:** Deploy with `nixos-rebuild switch`, confirm the service reads `/run/secrets/...` (or `/run/agenix/...`) cleanly, then remove the old secret declaration and encrypted file.

## Recommended Profiles

- **Choose `sops-nix`** for production infrastructure, multi-service application hosts, cloud-integrated environments (KMS/Vault), or whenever you rely on `sops.templates` and `restartUnits`.
- **Choose `agenix`** for minimalist workstations, small homelabs, or high-security environments where hiding secret key names in Git and using native SSH/`age` primitives without YAML parsers is a priority.
- **Avoid Git-committed static secrets altogether** when you need dynamic short-lived credentials, automatic lease revocation, or centralized audit logs—delegate those to [HashiCorp Vault Integration](03c-vault-integration.md).
