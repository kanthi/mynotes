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

## Home Manager ergonomics and boundaries

Home Manager can declaratively manage user packages, shell configuration, editor settings, and selected application files. It works either as a module integrated with a NixOS system or as a standalone user configuration. Desktop integrations and proprietary applications can need extra handling: GUI launchers may require desktop entries, Electron apps can have sandbox constraints, and credential tools should use their supported authentication path rather than putting secrets in Nix store files. Keep host-level services and privileged system policy in NixOS modules; user preferences belong in Home Manager. See [Home Manager integration notes](https://medium.com/level-up-coding/nix-home-manager-discoveries-and-learnings-ed42bfa1cd33).

## Migrating dotfiles without giving Home Manager ownership of everything

Home Manager can gradually take over a user's environment: start with packages and a small set of stable configuration files, then move shell, editor, and application settings when their module is mature enough. Back up existing files before activation because managed paths may be replaced by symlinks. Avoid managing the same file through both Home Manager and another dotfile tool. For systems that differ, split shared defaults from host-specific modules instead of using a long list of machine-name conditionals. A multi-machine example is [tidying a shared home directory with Nix](https://juliu.is/tidying-your-home-with-nix/); [dotfile management with Home Manager](https://gvolpe.com/blog/home-manager-dotfiles-management/) discusses module organization.

## Desktop and editor settings

Home Manager modules can declaratively manage supported desktop and editor settings alongside packages and dotfiles. GNOME settings may be expressed through dconf, but some state is still application-owned and should be verified after login rather than assumed from a successful system build. VS Code settings and extensions can also be managed; on macOS, application registration and unfree-license policy are additional platform concerns. Separate portable preferences from operating-system-specific integration and test changes in a user account before applying them to every host. References: [declarative GNOME configuration](https://hoverbear.org/blog/declarative-gnome-configuration-in-nixos/) and [VS Code configuration with Nix on macOS](https://davi.sh/blog/2024/11/nix-vscode/).

## Integrate Home Manager or run it separately

When the user environment should update with the operating system, import Home Manager as a NixOS module and pin it to the same nixpkgs revision. This gives a single rebuild and activation boundary, but couples user changes to host changes. Standalone Home Manager can suit non-NixOS hosts or independent user release cadence, at the cost of separate evaluation and activation. Choose one owner for each package and managed file so the system profile and Home Manager do not fight over the same configuration. Migration example: [adding Home Manager to NixOS](https://drakerossman.com/blog/how-to-add-home-manager-to-nixos).
