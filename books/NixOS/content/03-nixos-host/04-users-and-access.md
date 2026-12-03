---
title: Users and access
---

# Users and access

Declarative user management ensures `/etc/passwd`, `/etc/shadow`, `/etc/group`, and SSH authorized keys match the NixOS configuration on every activation. Leaving accounts mutable (`useradd`, `passwd`) introduces hidden local state that breaks reproducibility and masks unauthorized access.

## `users.mutableUsers = false` vs `true`

By default, NixOS sets `users.mutableUsers = true`, which allows imperative commands (`passwd`, `usermod`, `useradd`) to persist alongside Nix-declared users. For servers and managed workstations, set `users.mutableUsers = false`:

```nix
{ pkgs, ... }:

{
  users.mutableUsers = false;

  users.users.ops = {
    isNormalUser = true;
    description = "Operations Administrator";
    extraGroups = [ "wheel" "systemd-journal" ];
    shell = pkgs.zsh;
    # Prefer hashedPasswordFile (via sops-nix or agenix) over inline hashedPassword
    hashedPasswordFile = "/run/secrets/ops-password-hash";
    openssh.authorizedKeys.keys = [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleKeyDataHere ops@workstation"
    ];
  };

  # Lock root password login while keeping emergency console access controllable
  users.users.root.hashedPassword = "!";
}
```

With `users.mutableUsers = false`:
- `/etc/passwd` and `/etc/shadow` are regenerated from Nix expressions on every `switch`.
- Any imperative user created via `useradd` is deleted on the next activation.
- Any `passwd` change made at runtime is overwritten on the next activation.

> [!CAUTION]
> Setting `users.mutableUsers = false` without defining at least one `wheel` user's `hashedPassword` / `hashedPasswordFile` (or `openssh.authorizedKeys.keys` plus passwordless sudo if appropriate) locks you out of `sudo` and local TTY login. Always verify a working login and `sudo` path before disconnecting.

### Generating password hashes safely

Never store plaintext passwords in Nix files—every Nix string evaluated into a derivation or `/etc` file is world-readable inside `/nix/store`. Generate a `yescrypt` (`$y$...`) or `SHA-512` (`$6$...`) hash locally and either encrypt it with [sops-nix](../05-services-and-security/02-sops-nix.md) / [agenix](../05-services-and-security/03-agenix.md) into `hashedPasswordFile`, or (only for non-sensitive lab environments) use `hashedPassword`:

```bash
# Generate a yescrypt hash interactively without leaving the password in shell history
mkpasswd -m yescrypt
```

## Privilege escalation: `sudo`, `sudo-rs`, and `doas`

NixOS enables `security.sudo` by default for members of `wheel`. Harden `sudo` or switch to `sudo-rs` (Rust implementation available in `nixpkgs`) or `doas`:

```nix
{
  security.sudo = {
    enable = true;
    wheelNeedsPassword = true;
    execWheelOnly = true;
    extraConfig = ''
      Defaults timestamp_timeout=5
      Defaults env_reset
    '';
  };
}
```

`execWheelOnly = true` restricts the `sudo` binary's permissions (`04750`, group `wheel`) so non-`wheel` users and compromised service accounts cannot even execute `sudo` to probe for CVEs.

If you manage headless servers where operators authenticate exclusively via hardware-backed SSH keys (FIDO2/YubiKey) and need non-interactive deployment via `nixos-rebuild --sudo`, scope passwordless sudo tightly or require `wheelNeedsPassword = true` and pass `--ask-sudo-password` during interactive deploys.

## Hardening `services.openssh`

A production SSH daemon configuration disables password authentication, root login, and legacy cryptographic primitives:

```nix
{
  services.openssh = {
    enable = true;
    openFirewall = true;
    settings = {
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
      PermitRootLogin = "no";
      AuthenticationMethods = "publickey";
      AllowGroups = [ "wheel" ];
      X11Forwarding = false;
      AllowTcpForwarding = "no";
      MaxAuthTries = 3;
      LoginGraceTime = 30;
      KexAlgorithms = [
        "mlkem768x25519-sha256"
        "sntrup761x25519-sha512@openssh.com"
        "curve25519-sha256"
      ];
      Ciphers = [
        "chacha20-poly1305@openssh.com"
        "aes256-gcm@openssh.com"
      ];
    };
  };
}
```

> [!NOTE]
> `mlkem768x25519-sha256` (hybrid post-quantum key exchange, standardized in OpenSSH 9.9+) is supported on modern 2025–2026 NixOS hosts (`nixos-25.05` and `nixos-unstable`). If older SSH clients must connect, keep `curve25519-sha256` in `KexAlgorithms` as a fallback.

### Declarative authorized keys and `nix.settings.trusted-users`

Adding a user to `wheel` grants `sudo`, which grants root. Adding a user to `nix.settings.trusted-users` also grants **root-equivalent** privileges because trusted users can configure arbitrary Nix substituters, post-build hooks, and build sandboxes:

```nix
{
  nix.settings.trusted-users = [ "root" "@wheel" ];
}
```

Never grant `trusted-users` to unprivileged application accounts or CI runners that do not already have root-level trust.

## System users and declarative UID/GID allocation

Daemons should run under dedicated unprivileged accounts (`isSystemUser = true`) with static `group` names. NixOS modules automatically create system users and allocate UIDs/GIDs deterministically or via `ids.uids` / `ids.gids`:

```nix
{
  users.users.app-worker = {
    isSystemUser = true;
    group = "app-worker";
    home = "/var/lib/app-worker";
    createHome = true;
  };
  users.groups.app-worker = { };
}
```

If a shared NFS/Ceph volume requires identical numeric UIDs across multiple hosts, pin `uid` and `gid` explicitly rather than relying on dynamic allocation order.

## Failure modes and diagnostics

- **Locked out after setting `users.mutableUsers = false`**: Boot into a previous working generation from the boot menu, or boot with `init=/bin/sh` / live ISO to inspect `/etc/shadow` and `users.users.<name>`.
- **`sudo: unknown user` or `sudo` fails for a new group**: Verify the user's `extraGroups` includes `"wheel"` and re-login (SSH/TTY) so the new session picks up updated supplementary groups (`id`).
- **`sshd` rejects login despite valid key**: Check `AllowGroups` in `services.openssh.settings` and verify permissions on `/etc/ssh/authorized_keys.d/<user>` (managed automatically by NixOS when `openssh.authorizedKeys.keys` is used). Inspect live logs with `journalctl -u sshd -n 50`.
- **Shell not in `/etc/shells` error**: Setting `users.users.ops.shell = pkgs.zsh;` without enabling `programs.zsh.enable = true;` fails because `zsh` is not registered in `/etc/shells`. Always enable the corresponding `programs.<shell>.enable = true;` module.
