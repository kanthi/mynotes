---
title: Home Manager on NixOS
---

# Home Manager on NixOS

Home Manager extends NixOS's declarative model from `/etc` and systemd system units into `$HOME`—managing user packages, dotfiles, XDG defaults, and `systemd --user` services as immutable generations. On a NixOS host, embedding Home Manager as a NixOS module ties user and system state into a single atomic `nixos-rebuild switch` transaction.

## NixOS module vs standalone installation

Choose the deployment mode based on who owns the host and how rollbacks should work:

| Aspect | NixOS module (`home-manager.nixosModules.home-manager`) | Standalone (`home-manager switch --flake`) |
| :--- | :--- | :--- |
| Activation trigger | `sudo nixos-rebuild switch` | `home-manager switch` (unprivileged user) |
| Rollback behavior | System and user roll back together | User profile rolls back independently |
| Package evaluation | Shared with system via `useGlobalPkgs = true` | Separate `nixpkgs` instance |
| Target OS | NixOS only | NixOS, Fedora, Ubuntu, macOS |

On single-user workstations and NixOS servers, the NixOS module mode is preferred because it eliminates version skew between system libraries (such as Mesa, OpenSSL, or `xdg-desktop-portal`) and user applications.

## Production NixOS integration

Import `home-manager.nixosModules.home-manager` in your host or flake wiring and enable both `useGlobalPkgs` and `useUserPackages`:

```nix
# hosts/workstation/home-manager.nix
{ inputs, ... }:
{
  imports = [ inputs.home-manager.nixosModules.home-manager ];

  home-manager = {
    useGlobalPkgs = true;
    useUserPackages = true;
    backupFileExtension = "hm-bak";
    extraSpecialArgs = { inherit inputs; };

    users.alice = import ../../homes/alice@workstation.nix;
  };
}
```

- **`useGlobalPkgs = true`**: Reuses the host's instantiated `pkgs` (including `nixpkgs.overlays` and `nixpkgs.config.allowUnfree`). Without it, Home Manager evaluates a second copy of `nixpkgs` and ignores host overlays.
- **`useUserPackages = true`**: Installs user packages into `/etc/profiles/per-user/$USER` instead of `~/.nix-profile`, ensuring `nixos-rebuild` manages user binaries cleanly.
- **`backupFileExtension = "hm-bak"`**: Renames existing unmanaged dotfiles (like `~/.bashrc` or `~/.config/git/config`) instead of aborting activation on file collisions.

A minimal user profile defines `home.username`, `home.homeDirectory`, and `home.stateVersion`:

```nix
# homes/alice@workstation.nix
{ pkgs, ... }:
{
  home.username = "alice";
  home.homeDirectory = "/home/alice";
  home.stateVersion = "25.11";

  programs.home-manager.enable = true;

  home.packages = with pkgs; [
    ripgrep
    fd
    jq
  ];
}
```

> [!CAUTION]
> Never bump `home.stateVersion` just because you upgraded NixOS from `25.05` to `25.11`. `home.stateVersion` pins legacy default paths for stateful user directories (such as XDG data paths or mail/GPG defaults) to match the release when the home directory was first initialized.

## Activation mechanics and systemd units

During `nixos-rebuild switch`, NixOS generates a systemd unit named `home-manager-<user>.service` that runs the Home Manager activation script as the target user. This script:

1. Verifies there are no unmanaged file collisions (backing up collisions if `backupFileExtension` is set).
2. Links the new generation into `~/.local/state/nix/profiles/home-manager` (or system per-user profile).
3. Symlinks managed files into `$HOME` and `~/.config`.
4. Reloads or restarts changed `systemd --user` units.

Inspect activation logs whenever a user service or dotfile fails to update:

```bash
systemctl status home-manager-alice.service
journalctl -u home-manager-alice.service -n 50 --no-pager
```

## Failure modes

| Failure mode | Cause | Fix |
| :--- | :--- | :--- |
| `Existing file '/home/alice/.bashrc' is in the way` | Unmanaged file exists at target symlink path | Set `home-manager.backupFileExtension = "hm-bak"` or remove the old file |
| `nixpkgs.config.allowUnfree` ignored in Home Manager | `useGlobalPkgs = true` disables `home-manager`'s private `nixpkgs` config | Set `nixpkgs.config.allowUnfree = true` at the NixOS system level |
| `home-manager-<user>.service` fails on first boot | User home directory not yet created or wrong ownership | Ensure `users.users.<name>.isNormalUser = true` and `createHome = true` |
| `home-manager` CLI command not found | Standalone CLI not installed when using NixOS module mode | Either omit the CLI (rebuild via `nixos-rebuild`) or set `programs.home-manager.enable = true` |

To structure dotfiles, XDG directories, and generated configuration formats inside `homes/`, continue to [Home files and XDG](04-hm-files-xdg.md).
