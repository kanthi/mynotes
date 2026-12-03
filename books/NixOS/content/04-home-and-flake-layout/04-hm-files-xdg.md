---
title: Home files and XDG
---

# Home files and XDG

Home Manager provides structured modules (`programs.*`) for common tools, but production workstations always require custom configuration files, wrapper scripts, and MIME associations. Managing these through `home.file` and `xdg.configFile` keeps `$HOME` clean, enforces XDG Base Directory compliance, and prevents configuration drift—provided you respect the boundary between read-only Nix store symlinks and mutable application state.

## Enforcing XDG Base Directories

Enabling `xdg.enable = true` exports `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME`, and `XDG_STATE_HOME` in the user session and configures supported Home Manager modules to write into `~/.config`, `~/.local/share`, `~/.cache`, and `~/.local/state` instead of cluttering `~/` with dotfiles.

```nix
# homes/common/xdg.nix
{ pkgs, ... }:
{
  xdg = {
    enable = true;

    userDirs = {
      enable = true;
      createDirectories = true;
      desktop = null;
      templates = null;
      publicShare = null;
    };

    mimeApps = {
      enable = true;
      defaultApplications = {
        "text/html" = "firefox.desktop";
        "x-scheme-handler/http" = "firefox.desktop";
        "x-scheme-handler/https" = "firefox.desktop";
        "application/pdf" = "org.pwmt.zathura.desktop";
      };
    };
  };
}
```

## home.file vs xdg.configFile vs pkgs.formats

Use `xdg.configFile` for anything under `$XDG_CONFIG_HOME` (`~/.config`), `xdg.dataFile` for `$XDG_DATA_HOME` (`~/.local/share`), and `home.file` only for paths that do not support XDG (such as `~/.ssh/config` or `~/.local/bin` scripts).

Prefer `pkgs.formats` over raw multiline strings whenever an application expects JSON, TOML, YAML, or INI—Nix validates the structure at evaluation time and serializes valid syntax into the store:

```nix
# homes/common/files.nix
{ pkgs, ... }:
let
  tomlFormat = pkgs.formats.toml { };
in
{
  # 1. Type-safe generated TOML under ~/.config/mise/config.toml
  xdg.configFile."mise/config.toml".source = tomlFormat.generate "mise-config.toml" {
    settings.experimental = true;
    tools.node = "22";
  };

  # 2. Executable helper script under ~/.local/bin/tmux-session
  home.file.".local/bin/tmux-session" = {
    executable = true;
    text = ''
      #!/usr/bin/env bash
      set -euo pipefail
      exec ${pkgs.tmux}/bin/tmux new-session -As main
    '';
  };

  # 3. Directory tree symlinked recursively so sibling runtime files remain writable
  xdg.configFile."nvim/lua" = {
    source = ./nvim-lua;
    recursive = true;
  };
}
```

Setting `recursive = true` on a directory links individual files inside `~/.config/nvim/lua/` rather than symlinking the parent directory itself, allowing Neovim or plugins to write sibling files like `lazy-lock.json` without hitting a read-only store error.

## Read-only symlinks vs mutable app state

Every file created by `home.file` or `xdg.configFile` is a symlink into `/nix/store`, which is mounted read-only (`0444` / `0555`). Desktop applications that rewrite their own config file in place (VS Code `settings.json`, KDE Plasma panels, or Chromium preferences) will fail with `EACCES` or `EROFS` if their config is a store symlink.

Handle mutable configs using one of three patterns:

1. **Split immutable from mutable**: Keep static configuration in Nix (`programs.vscode.profiles.default.userSettings`) or an `include` file, and leave runtime state unmanaged.
2. **Copy on activation instead of symlinking**: Use `home.activation` when an app only needs initial seeding or tolerates overwrite on rebuild:

```nix
{ lib, ... }:
{
  home.activation.seedMutableApp = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
    target="$HOME/.config/myapp/settings.json"
    if [ ! -e "$target" ]; then
      install -Dm644 "${./myapp-default.json}" "$target"
    fi
  '';
}
```

3. **Out-of-store symlinks for live iteration**: Use `config.lib.file.mkOutOfStoreSymlink` when actively editing a config (such as a window manager theme) without running `nixos-rebuild switch` on every keystroke:

```nix
{ config, ... }:
{
  xdg.configFile."hypr/hyprland.conf".source =
    config.lib.file.mkOutOfStoreSymlink "${config.home.homeDirectory}/nix-config/homes/common/hyprland.conf";
}
```

> [!WARNING]
> `mkOutOfStoreSymlink` bypasses the Nix store and points directly to a local path. If that path does not exist on another host—or if you deploy the flake remotely—the symlink will be broken. Reserve it for local development and replace it with a store path before committing fleet-wide configs.

## Reloading daemons on file change

Use `onChange` to trigger a reload only when the target file's store hash actually changes between generations:

```nix
{ pkgs, ... }:
{
  xdg.configFile."mako/config" = {
    text = ''
      default-timeout=5000
      border-radius=8
    '';
    onChange = ''
      ${pkgs.mako}/bin/makoctl reload || true
    '';
  };
}
```

## Failure modes

| Failure mode | Cause | Fix |
| :--- | :--- | :--- |
| App crashes saving preferences (`EROFS` / `Permission denied`) | App attempts in-place write to `/nix/store` symlink | Use `recursive = true` for directories, seed via `home.activation`, or disable app auto-save |
| Dangling symlink after removing `xdg.configFile` entry | Broken path in `mkOutOfStoreSymlink` or external tool | Verify target with `ls -la ~/.config/<app>`; Home Manager removes managed symlinks automatically on next switch |
| `~/.local/bin` scripts not found in interactive shells | `home.sessionPath` not appended or login shell bypassed | Add `home.sessionPath = [ "$HOME/.local/bin" ];` and verify `echo "$PATH"` |
| `onChange` hook fails and aborts entire `nixos-rebuild` | Daemon not running during headless or TTY activation | Guard reload commands with `|| true` or check `systemctl --user is-active` |

To configure shells, editors, and user-level systemd daemons on top of this XDG foundation, see [Shell and editor configuration](04b-shell-and-editor-configuration.md) and [Home Manager services](05-hm-services.md).
