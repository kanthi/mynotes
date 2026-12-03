---
title: Home Manager on Fedora (standalone)
---

# Home Manager on Fedora (standalone)

Standalone Home Manager applies Nix's declarative, generation-based configuration model to your user environment (`$HOME`) on Fedora without replacing the underlying operating system. Instead of scattering ad-hoc edits across `~/.bashrc`, `~/.config/`, and `~/.local/share/systemd/user/`, you declare packages, dotfiles, shell integrations, and user services in a flake, build a single immutable profile derivation, and activate it atomically.

## How standalone Home Manager works on Fedora

On NixOS, Home Manager can run as a NixOS module tied to `nixos-rebuild`. On Fedora, it runs as an independent CLI (`home-manager`) backed by the Fedora-installed `nix-daemon` (see [Fedora 44 install](02-fedora-44-install.md)).

When you run `home-manager switch`, the following pipeline executes:

```text
~/.config/home-manager/flake.nix + home.nix
        │
        ▼  nix build
/nix/store/<hash>-home-manager-generation/
  ├── activate               (idempotent activation script)
  ├── home-files/            (symlink tree for $HOME dotfiles)
  └── home-path/             (merged bin/, share/, lib/ of home.packages)
        │
        ▼  activate
~/.local/state/nix/profiles/home-manager  ──►  symlinked to new generation
~/.local/state/home-manager/gcroots/      ──►  GC root updated
$HOME/*                                   ──►  dotfiles & ~/.nix-profile linked
systemd --user                            ──►  reloaded & units restarted
```

Every switch creates a new GC root in `~/.local/state/nix/profiles/home-manager`, meaning previous user environments remain intact in `/nix/store` until you explicitly expire and garbage-collect them (see [Store, profiles, and GC](03-store-profiles-and-gc.md)).

## Bootstrapping a flake-based configuration

Create `~/.config/home-manager` and initialize a flake that pins both `nixpkgs` and `home-manager` to matching release branches. Matching the `home-manager` branch to `nixpkgs` prevents module option mismatches and evaluation errors.

```bash
mkdir -p ~/.config/home-manager
```

Write `~/.config/home-manager/flake.nix`:

```nix
{
  description = "Standalone Home Manager configuration on Fedora";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

    home-manager = {
      url = "github:nix-community/home-manager/release-26.05";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    { nixpkgs, home-manager, ... }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
    in
    {
      homeConfigurations."alice@fedora-ws" = home-manager.lib.homeManagerConfiguration {
        inherit pkgs;
        modules = [ ./home.nix ];
      };
    };
}
```

> [!IMPORTANT]
> Replace `alice@fedora-ws` with your actual `<username>@<hostname>` or pass `--flake ~/.config/home-manager#alice@fedora-ws` explicitly. When no `#attr` fragment is given, `home-manager` looks up `"$USER@$HOSTNAME"`, then `"$USER"`.

Write `~/.config/home-manager/home.nix`:

```nix
{ pkgs, ... }:

{
  home.username = "alice";
  home.homeDirectory = "/home/alice";

  # Pin the state format to the release you first installed with.
  # Do not bump this casually on later upgrades.
  home.stateVersion = "26.05";

  # Required on non-NixOS distributions for XDG data dirs,
  # MIME integration, and desktop file indexing.
  targets.genericLinux.enable = true;

  # Let Home Manager install and manage itself.
  programs.home-manager.enable = true;

  home.packages = with pkgs; [
    ripgrep
    fd
    jq
    yq-go
    bat
    eza
    htop
  ];

  home.sessionVariables = {
    EDITOR = "nvim";
    PAGER = "less -FR";
  };

  programs.bash = {
    enable = true;
    enableCompletion = true;
    shellAliases = {
      ll = "eza -la --git";
      hm-switch = "home-manager switch --flake ~/.config/home-manager#alice@fedora-ws";
    };
  };

  programs.git = {
    enable = true;
    settings = {
      user = {
        name = "Alice Example";
        email = "alice@example.org";
      };
      init.defaultBranch = "main";
      pull.rebase = true;
    };
  };
}
```

### First activation

Because `home-manager` is not yet on `PATH`, run the initial switch directly from the flake using `nix run`:

```bash
nix run github:nix-community/home-manager/release-26.05 -- \
  switch --flake ~/.config/home-manager#alice@fedora-ws
```

Once this completes, `programs.home-manager.enable = true;` places `home-manager` into your profile. Open a new login shell (or source `~/.nix-profile/etc/profile.d/hm-session-vars.sh`) and verify:

```bash
which home-manager
home-manager generations
```

> [!TIP]
> Track `~/.config/home-manager` in Git (`git init && git add flake.nix flake.lock home.nix`). Nix flakes only read files tracked by Git (or present in the working tree if not a Git repo); untracked files in a Git repository are invisible to `nix` evaluation.

## Managing dotfiles, XDG config, and user services

Home Manager provides structured modules (`programs.*`, `services.*`) as well as raw file placement (`home.file` and `xdg.configFile`).

### Declarative dotfiles and `xdg.configFile`

Prefer `xdg.configFile` for files under `~/.config/` and `home.file` for legacy paths under `~/`:

```nix
{
  xdg.configFile."ripgrep/config".text = ''
    --smart-case
    --hidden
    --glob=!.git/*
  '';

  home.sessionVariables = {
    RIPGREP_CONFIG_PATH = "$HOME/.config/ripgrep/config";
  };
}
```

Home Manager writes the file into `/nix/store` as a read-only derivation and symlinks `~/.config/ripgrep/config` to it. Attempting to edit the symlink target in place fails because `/nix/store` is immutable; changes go through `home.nix` and `home-manager switch`.

### Systemd user services

Home Manager generates systemd user units in `~/.config/systemd/user/` and reloads `systemd --user` automatically during activation:

```nix
{ pkgs, ... }:

{
  systemd.user.services.syncthing-inotify-check = {
    Unit = {
      Description = "Log disk usage of ~/Sync";
    };
    Service = {
      Type = "oneshot";
      ExecStart = "${pkgs.coreutils}/bin/du -sh %h/Sync";
    };
  };

  systemd.user.timers.syncthing-inotify-check = {
    Unit = {
      Description = "Periodic ~/Sync size check";
    };
    Timer = {
      OnCalendar = "hourly";
      Persistent = true;
    };
    Install = {
      WantedBy = [ "timers.target" ];
    };
  };
}
```

Verify active units after switching:

```bash
systemctl --user status syncthing-inotify-check.timer
```

## Non-NixOS desktop and shell integration

On Fedora, `targets.genericLinux.enable = true;` adjusts XDG environment variables and desktop integration so Nix-installed CLI and desktop tools behave cleanly alongside Fedora's `/usr/share`:

- Prepends `~/.nix-profile/share` to `XDG_DATA_DIRS` so desktop entries, icons, and `man` pages are discoverable.
- Generates `~/.profile` and `~/.config/environment.d/10-home-manager.conf` so both login shells and GNOME/KDE graphical sessions inherit `home.sessionVariables` and `PATH`.

> [!WARNING]
> If you do not let Home Manager manage your shell (`programs.bash.enable = true;` or `programs.zsh.enable = true;`), you must source `~/.nix-profile/etc/profile.d/hm-session-vars.sh` manually from your Fedora `~/.bashrc` or `~/.zshrc`; otherwise `home.sessionVariables` will not be set in interactive terminals.

## Rollbacks and generation lifecycle

Every `home-manager switch` appends a numbered generation. List them at any time:

```bash
home-manager generations
```

Example output:

```text
2026-12-03 18:10 : id 14 -> /nix/store/8x...-home-manager-generation
2026-12-03 16:42 : id 13 -> /nix/store/2q...-home-manager-generation
```

To roll back to generation `13` without modifying `home.nix`, execute its `activate` script directly:

```bash
/nix/store/2q...-home-manager-generation/activate
```

To prune old generations older than 14 days and reclaim store space:

```bash
home-manager expire-generations "-14 days"
nix store gc
```

## Failure modes and troubleshooting

| Symptom | Root cause | Fix |
|---------|------------|-----|
| `Existing file '/home/alice/.bashrc' is in the way` | Home Manager refuses to overwrite unmanaged dotfiles | Back up or pass `-b backup` once: `home-manager switch -b backup --flake ...` |
| `error: path '.../home.nix' does not exist` in a Git repo | Flake evaluation ignores untracked files in Git repos | Run `git add home.nix` before `home-manager switch` |
| `Failed to connect to bus: No medium found` during `systemctl --user` | Running over `su` or non-PAM SSH session without `XDG_RUNTIME_DIR` / `DBUS_SESSION_BUS_ADDRESS` | Log in via proper `ssh` or `machinectl shell`; avoid `su - alice` for user-unit activation |
| `home.sessionVariables` missing in GNOME/KDE apps | Graphical session started before `~/.profile` was read, or `targets.genericLinux.enable` is false | Set `targets.genericLinux.enable = true;`, log out and back in so `systemd --user` reads `environment.d` |
| Evaluation error on unknown option | `home-manager` input is on a different branch than `nixpkgs` | Match `home-manager` branch (`release-26.05`) to `nixpkgs` (`nixos-26.05`) and run `nix flake update` |

Next: decide which packages belong in Fedora's package manager versus Nix in [dnf and Nix coexistence](06-dnf-and-nix-coexistence.md), or jump ahead to [Bridge to NixOS](08-bridge-to-nixos.md) when planning a full host migration.
