---
title: agenix (comparison)
---

# agenix (comparison)

`agenix` applies the Unix philosophy to NixOS secret management: one `age`-encrypted `.age` file per secret, a minimal `secrets.nix` mapping file, and a small shell/activation wrapper that decrypts secrets into `/run/agenix` at boot. Rather than parsing structured YAML or JSON trees like `sops-nix`, `agenix` treats every secret as an opaque byte stream encrypted with `age` (or its Rust implementation `rage`).

## Architecture and File Layout

An `agenix` setup consists of two parts: a `secrets.nix` metadata file used solely by the `agenix` CLI on the operator's workstation, and NixOS module declarations evaluated on the target host.

In `secrets.nix`, each `.age` file is mapped to the list of SSH or `age` public keys permitted to decrypt it:

```nix
let
  alice = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAdminAliceKeyMaterial...";
  bob = "age1ql3z7hjy54pw3hyww5ayyfg7zqgvc7w3j2elw8zmrj2kg5sfn9aqmcac8p";
  users = [ alice bob ];

  edge01 = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHostEdge01KeyMaterial...";
  db01 = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHostDb01KeyMaterial...";
  systems = [ edge01 db01 ];
in
{
  "wireguard-edge01.age".publicKeys = [ edge01 ] ++ users;
  "postgres-rep.age".publicKeys = [ db01 edge01 ] ++ users;
  "backup-restic-env.age".publicKeys = users ++ systems;
}
```

> [!NOTE]
> `secrets.nix` is never imported by your NixOS system configuration. NixOS only evaluates the `.age` ciphertext files referenced by `age.secrets.<name>.file`.

## Flake and NixOS Configuration

Add `agenix` to `flake.nix` and import `agenix.nixosModules.default`:

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    agenix = {
      url = "github:ryantm/agenix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, agenix, ... }: {
    nixosConfigurations.edge01 = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        agenix.nixosModules.default
        ./hosts/edge01/configuration.nix
      ];
    };
  };
}
```

In `hosts/edge01/configuration.nix`, declare the secrets and point services to their runtime paths under `/run/agenix`:

```nix
{ config, ... }:
{
  # Default identityPaths includes /etc/ssh/ssh_host_ed25519_key and rsa_key;
  # override explicitly for impermanent root setups.
  age.identityPaths = [ "/persist/etc/ssh/ssh_host_ed25519_key" ];

  age.secrets = {
    wireguard-edge01 = {
      file = ../../secrets/wireguard-edge01.age;
      owner = "systemd-network";
      group = "systemd-network";
      mode = "0400";
    };

    backup-restic-env = {
      file = ../../secrets/backup-restic-env.age;
      mode = "0400";
    };
  };

  services.restic.backups.daily = {
    environmentFile = config.age.secrets.backup-restic-env.path;
    repository = "s3:s3.example.com/edge01-backups";
    paths = [ "/var/lib" ];
  };
}
```

## CLI Workflow and Rekeying

Authoring and rotating secrets happens through the `agenix` CLI (typically exposed in a flake `devShell`):

```bash
# Create or edit a secret using $EDITOR in a temporary tmpfs directory
nix run github:ryantm/agenix -- -e wireguard-edge01.age

# Re-encrypt all secrets after adding or removing a key in secrets.nix
nix run github:ryantm/agenix -- -r
```

Because `age` natively supports SSH Ed25519 and RSA keys without converting them to `age1...` strings, `agenix` eliminates the `ssh-to-age` translation step required by `sops-nix`. For faster decryption or `age` plugin support (such as `age-plugin-yubikey`), set `age.ageBin = "${pkgs.rage}/bin/rage";` in your NixOS module.

## Side-by-Side Comparison with `sops-nix`

While both tools decrypt secrets into `tmpfs` during system activation, their data formats and operational ergonomics diverge sharply:

| Dimension | `agenix` | `sops-nix` |
| :--- | :--- | :--- |
| **Storage unit** | One `.age` file per secret | Multi-key YAML, JSON, dotenv, or binary files |
| **Metadata exposure** | None; entire file is opaque `age` ciphertext | Key names and structure are visible in YAML/JSON; only values are encrypted |
| **Native SSH keys** | Uses `ssh-ed25519` / `ssh-rsa` directly in `secrets.nix` | Requires `ssh-to-age` conversion to `age1...` in `.sops.yaml` |
| **Config templating** | None built-in; pass `EnvironmentFile`, `LoadCredential`, or use external scripts | Built-in `sops.templates` with `sops.placeholder` substitution |
| **Service restarts** | Manual (or via `systemd` path/restart triggers) | Built-in `restartUnits` and `reloadUnits` per secret |
| **Git diffing** | Binary-like diff per `.age` file; zero merge conflicts across unrelated secrets | Line-by-line key diffs; concurrent edits to the same YAML file can conflict |
| **Cloud KMS / PGP** | `age` and `age` plugins only | `age`, PGP, AWS KMS, GCP KMS, Azure Key Vault, HashiCorp Vault Transit |

### Runtime Activation Behavior

During `nixos-rebuild switch`, `agenix` runs an activation script (`system.activationScripts.agenix`) that creates a new generation directory `/run/agenix.d/<generation>`, decrypts each secret into it, updates the `/run/agenix` symlink atomically, and prunes older `/run/agenix.d` directories.

```text
/run/agenix -> /run/agenix.d/2
/run/agenix.d/2/wireguard-edge01   (0400 systemd-network:systemd-network)
/run/agenix.d/2/backup-restic-env  (0400 root:root)
```

If you need a stable path outside `/run/agenix`, set `age.secrets.<name>.path = "/etc/wireguard/private.key";` and `symlink = false;` (or keep the default symlink).

## Failure Modes and Limitations

- **Passphrase-protected SSH keys:** If an operator's key in `age.identityPaths` has a passphrase, non-interactive boot decryption hangs or fails. Always restrict `age.identityPaths` on servers to passwordless host keys.
- **Impermanence ordering:** Like `sops-nix`, `agenix` decrypts during stage-2 activation. If `/etc/ssh/ssh_host_ed25519_key` is bind-mounted from `/persist` late in boot, point `age.identityPaths` directly at the `/persist/...` path.
- **No built-in templating:** When a legacy daemon requires a single JSON/INI config containing two secrets and ten non-secret flags, `agenix` forces you to either encrypt the entire config file (losing Git readability for non-secret flags) or write a `systemd` `ExecStartPre` script with `jq`/`envsubst` to assemble the file at runtime.
- **Rekeying requires an authorized key:** Running `agenix -r` decrypts and re-encrypts every file in `secrets.nix`. If an operator's key is missing from even one `.age` file, `agenix -r` will fail on that file unless `--passphrase` or an existing authorized key is available.
