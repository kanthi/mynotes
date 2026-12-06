---
title: Operator Keys and Groups
---

# Operator Keys and Groups

On mutable Linux fleets, SSH keys and `sudo` rules accumulate in `~/.ssh/authorized_keys` and `/etc/sudoers.d/` over years of incident response, making offboarding error-prone and audits unreliable. In NixOS, setting `users.mutableUsers = false` and generating accounts from a single declarative registry guarantees that the exact set of authorized operators on every host matches the current Git commit—no stale keys, no hidden local passwords, and no manual `visudo` drift.

## Designing a Centralized Key and Group Registry

Rather than repeating `users.users.alice` across `hosts/*.nix`, define all operators in one pure Nix data file (for example `lib/operators.nix`). Each operator entry records their username, stable UID, SSH public keys, optional `age` public key (for `sops-nix` or `agenix`), and assigned fleet roles:

```nix
# lib/operators.nix
{
  operators = {
    alice = {
      uid = 1001;
      description = "Alice Chen (Platform Lead)";
      sshKeys = [
        "sk-ssh-ed25519@openssh.com AAAAGnNrLXNzaC1lZDI1NTE5QG9wZW5zc2guY29t... alice@yubikey-1"
        "sk-ssh-ed25519@openssh.com AAAAGnNrLXNzaC1lZDI1NTE5QG9wZW5zc2guY29t... alice@yubikey-backup"
      ];
      ageKey = "age1ql3z7hjy54pw3hyww5ayyfg7zqgvc7w3j2elw8zmrj2kg5sfn9aqmcac8p";
      roles = [ "infra-admins" "deployers" ];
    };

    bob = {
      uid = 1002;
      description = "Bob Patel (SRE)";
      sshKeys = [
        "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI... bob@workstation"
      ];
      ageKey = "age1yubikey1qv...bob";
      roles = [ "deployers" "observers" ];
    };

    carol = {
      uid = 1003;
      description = "Carol Diaz (On-Call Read-Only)";
      sshKeys = [
        "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI... carol@workstation"
      ];
      roles = [ "observers" ];
    };
  };
}
```

### Generating NixOS Users and Groups from the Registry

A companion module (`modules/users.nix`) transforms `lib/operators.nix` into `users.users`, `users.groups`, and `nix.settings.trusted-users`. Hosts or roles can then opt in to specific groups without duplicating key material:

```nix
# modules/users.nix
{ lib, config, ... }:

let
  inherit (import ../lib/operators.nix) operators;

  hasRole = role: op: builtins.elem role op.roles;

  activeOperators = lib.filterAttrs (_: op:
    lib.any (r: builtins.elem r config.fleet.allowedOperatorRoles) op.roles
  ) operators;
in
{
  options.fleet.allowedOperatorRoles = lib.mkOption {
    type = lib.types.listOf lib.types.str;
    default = [ "infra-admins" "deployers" "observers" ];
    description = "Operator roles granted SSH access on this host.";
  };

  config = {
    users.mutableUsers = false;

    users.groups = {
      infra-admins = {};
      deployers = {};
      observers = {};
    };

    users.users = lib.mapAttrs (name: op: {
      isNormalUser = true;
      inherit (op) uid description;
      extraGroups =
        op.roles
        ++ lib.optionals (hasRole "infra-admins" op) [ "wheel" "systemd-journal" ]
        ++ lib.optionals (hasRole "observers" op) [ "systemd-journal" ];
      openssh.authorizedKeys.keys = op.sshKeys;
    }) activeOperators;
  };
}
```

With `fleet.allowedOperatorRoles`, a sensitive database or PKI host can restrict access exclusively to `[ "infra-admins" ]`, while staging or runner nodes allow all three roles.

## Role-Based Access and Least Privilege

Separating operators into distinct capability tiers prevents routine observability or deployment accounts from holding unrestricted root privileges.

### Why `nix.settings.trusted-users` Is Root-Equivalent

A common mistake in NixOS fleet configs is adding `@deployers` or `@users` to `nix.settings.trusted-users` so operators can run `nix copy` or `nixos-rebuild`. In reality, **anyone in `trusted-users` effectively has root access on the machine**:

- A trusted user can pass `--option post-build-hook /tmp/evil.sh` or disable the build sandbox (`--option sandbox false`), executing arbitrary code as a build user or reading host files.
- A trusted user can import unsigned NARs into `/nix/store`, overriding system binaries if they can trigger an activation or trick another user's `PATH`.

Apply strict separation:

| Role | `wheel` (sudo) | `trusted-users` | Typical Capabilities |
| :--- | :--- | :--- | :--- |
| `infra-admins` | Yes | Yes (via `@wheel`) | Break-glass debugging, emergency `nixos-rebuild`, hardware recovery |
| `deployers` | Scoped or via CI | Dedicated deploy user only | Triggering signed `deploy-rs` / Colmena switches or pushing signed closures |
| `observers` | No | No | `journalctl`, `systemctl status`, `htop`, reading Prometheus metrics |

> [!CAUTION]
> Never add general developer accounts or `observers` to `nix.settings.trusted-users`. If `observers` need to query the store, they already have read access through `allowed-users = [ "*" ]` without needing `trusted-users`.

### Separating CI Deployment Accounts from Human Operators

For automated deployments (GitHub Actions, Buildkite, or a central Colmena controller), create a dedicated non-interactive `deploy` system user rather than sharing a human operator's key:

```nix
users.users.deploy = {
  isSystemUser = true;
  group = "deploy";
  shell = pkgs.bashInteractive;
  openssh.authorizedKeys.keys = [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI... ci-deployer@infra"
  ];
};
users.groups.deploy = {};

nix.settings.trusted-users = [ "root" "@wheel" "deploy" ];
```

If using `deploy-rs` or Colmena without full `sudo`, you can scope `security.sudo.extraRules` for `deploy` strictly to `NOPASSWD` on `/run/current-system/sw/bin/switch-to-configuration` or `nix-env --profile /nix/var/nix/profiles/system --set *`.

## Hardware-Backed Keys and Secret Synchronization

### Preferring FIDO2 Hardware Keys (`sk-ssh-ed25519`)

OpenSSH 8.2+ natively supports FIDO2 security keys (`sk-ssh-ed25519@openssh.com`). Generating a hardware-backed key with `ssh-keygen -t ed25519-sk -O resident` ensures the private key never leaves the physical token and requires physical touch for every SSH session. Always register **two** hardware keys per admin (primary + offline backup) in `lib/operators.nix` so a lost YubiKey does not lock an engineer out during an outage.

### Keeping Secret Recipients in Sync

When an operator leaves or rotates a key, removing them from `lib/operators.nix` revokes SSH access on the next deployment—but they can still decrypt historical or current `sops-nix`/`agenix` secrets if their `age` key remains in `.sops.yaml` or `secrets.nix`.

Drive your `agenix` `secrets.nix` directly from the same `lib/operators.nix` file:

```nix
# secrets/secrets.nix
let
  inherit (import ../lib/operators.nix) operators;
  adminAgeKeys = builtins.map (op: op.ageKey)
    (builtins.filter (op: builtins.elem "infra-admins" op.roles)
      (builtins.attrValues operators));
in
{
  "wireguard-privkey.age".publicKeys = adminAgeKeys ++ [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI... host-hydra01"
  ];
}
```

After editing `lib/operators.nix`, run `agenix -r` (or `sops updatekeys`) and rotate the underlying secret values (API tokens, database passwords) that the departed operator had access to.

## Failure Modes and Lockout Prevention

### Self-Lockout via `mutableUsers = false`

If `users.mutableUsers = false` is enabled and a typo in `lib/operators.nix` removes all admin SSH keys—or if `openssh.settings.AllowUsers` is misconfigured—you will be locked out of every host simultaneously upon `switch`.

Mitigate lockout risk before deploying key changes:

1. Validate the evaluated `users.users` output locally before pushing:
   ```bash
   nix eval .#nixosConfigurations.hydra01.config.users.users.alice.openssh.authorizedKeys.keys
   ```
2. Test on a single `non-critical` host first using `nixos-rebuild test` (which reverts on reboot) or `deploy-rs` magic rollback.
3. Maintain an out-of-band serial console (IPMI/iDRAC, cloud serial console, or Tailscale SSH fallback) with a root password hash stored only in an offline break-glass vault if `PermitRootLogin` is disabled.
