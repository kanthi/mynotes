---
title: Shell and Editor Configuration
---

# Shell and Editor Configuration

Declarative shell and editor management in Home Manager turns interactive tooling—prompts, completions, keybindings, language servers, and formatters—into reproducible artifacts pinned to `nixpkgs`. Instead of mutating `~/.zshrc` or running imperative plugin installers (`oh-my-zsh`, `mason.nvim`), Home Manager generates read-only configuration files in `/nix/store` and symlinks them into `$HOME` or `$XDG_CONFIG_HOME`.

## System vs. Home Manager Boundaries

When using Home Manager as a NixOS module, shell responsibilities split cleanly between the system plane and the user plane:

| Concern | Owner | Reason |
|---|---|---|
| Registering `/etc/shells` and login shell | NixOS (`programs.zsh.enable = true;`) | PAM and `chsh` require valid entries in `/etc/shells` |
| Setting user's default shell | NixOS (`users.users.<name>.shell = pkgs.zsh;`) | Stored in `/etc/passwd` at system activation |
| User aliases, functions, plugins, prompt | Home Manager (`programs.zsh`) | Per-user preferences that iterate independently of host policy |
| Session environment variables | Home Manager (`home.sessionVariables`) | Sourced on login and exported to user shells |

> [!IMPORTANT]
> If you enable `programs.zsh.enable = true` only in Home Manager without enabling `programs.zsh.enable = true` in NixOS (or adding `pkgs.zsh` to `environment.shells`), `chsh` and display managers may reject the login shell because it is absent from `/etc/shells`.

## Configuring Zsh, Fish, and Modern CLI Tools

Modern Home Manager (24.11 through 26.05) replaced legacy `programs.zsh.initExtra` and `initExtraBeforeCompInit` options with `programs.zsh.initContent` combined with `lib.mkOrder` priorities:

- `lib.mkOrder 500` (or `lib.mkBefore`): runs before `compinit` (suitable for `fpath` additions or `p10k` instant prompt).
- `lib.mkOrder 550`: `compinit` initialization.
- `lib.mkOrder 1000` (default): standard `.zshrc` configuration.
- `lib.mkOrder 1500` (or `lib.mkAfter`): runs at the end of `.zshrc`.

```nix
# homes/alice/shell.nix
{ config, lib, pkgs, ... }:
{
  home.sessionVariables = {
    EDITOR = "nvim";
    VISUAL = "nvim";
    MANPAGER = "less -R --use-color -Dd+r -Du+b";
  };

  home.sessionPath = [
    "${config.home.homeDirectory}/.local/bin"
  ];

  programs.zsh = {
    enable = true;
    dotDir = "${config.xdg.configHome}/zsh";
    enableCompletion = true;
    autosuggestion.enable = true;
    syntaxHighlighting.enable = true;

    history = {
      size = 50000;
      save = 50000;
      path = "${config.xdg.dataHome}/zsh/history";
      ignoreDups = true;
      ignoreSpace = true;
      share = true;
    };

    shellAliases = {
      ll = "eza -la --git";
      cat = "bat --paging=never";
      grep = "rg";
    };

    initContent = lib.mkMerge [
      (lib.mkOrder 500 ''
        # Prevent compinit from complaining about /nix/store directory ownership
        ZSH_DISABLE_COMPFIX=true
      '')
      (lib.mkOrder 1000 ''
        bindkey -e
        bindkey '^[[A' history-search-backward
        bindkey '^[[B' history-search-forward
      '')
    ];
  };

  programs.starship = {
    enable = true;
    enableZshIntegration = true;
    settings = {
      add_newline = false;
      nix_shell.symbol = "nix ";
      direnv.disabled = false;
    };
  };

  programs.atuin = {
    enable = true;
    enableZshIntegration = true;
    settings = {
      auto_sync = false;
      style = "compact";
    };
  };

  programs.zoxide = {
    enable = true;
    enableZshIntegration = true;
  };

  programs.fzf = {
    enable = true;
    enableZshIntegration = true;
  };

  home.packages = with pkgs; [
    bat
    eza
    fd
    ripgrep
  ];
}
```

If you prefer Fish (`programs.fish.enable = true`), Fish's startup model avoids `compinit` overhead and natively supports abbreviations (`shellAbbrs`), which expand inline before execution so shell history records the full command rather than an alias.

> [!TIP]
> Setting `programs.zsh.dotDir = "${config.xdg.configHome}/zsh"` keeps `~/.zshrc` out of `$HOME` by placing Zsh dotfiles under `~/.config/zsh` and writing a minimal `~/.zshenv` that exports `ZDOTDIR`. See [Home files and XDG](04-hm-files-xdg.md) for XDG directory layout conventions.

## Declarative Editor Configuration

NixOS does not provide a global FHS `/usr/lib` or `/lib64/ld-linux-x86-64.so.2`. Consequently, editor plugin managers that download precompiled binaries at runtime—most notably `mason.nvim` for Neovim or marketplace language-server downloads in VS Code—fail with `ENOENT` or `No such file or directory` when executing dynamically linked binaries.

### Neovim with `programs.neovim`

The reliable NixOS pattern is to declare Neovim, its tree-sitter grammars, and all external LSP servers, linters, and formatters in `extraPackages`. That places every binary on Neovim's wrapper `PATH` without polluting the user's global `home.packages`:

```nix
# homes/alice/neovim.nix
{ pkgs, ... }:
{
  programs.neovim = {
    enable = true;
    defaultEditor = true;
    viAlias = true;
    vimAlias = true;
    withNodeJs = false;
    withPython3 = false;
    withRuby = false;

    extraPackages = with pkgs; [
      # Language servers
      nil
      nixd
      lua-language-server
      gopls
      rust-analyzer
      typescript-language-server

      # Formatters & linters
      nixfmt-rfc-style
      stylua
      ripgrep
      fd
    ];

    plugins = with pkgs.vimPlugins; [
      nvim-lspconfig
      (nvim-treesitter.withPlugins (p: [
        p.bash
        p.go
        p.lua
        p.markdown
        p.nix
        p.rust
        p.toml
        p.yaml
      ]))
      telescope-nvim
      gitsigns-nvim
      catppuccin-nvim
    ];

    initLua = ''
      vim.opt.number = true
      vim.opt.relativenumber = true
      vim.opt.expandtab = true
      vim.opt.shiftwidth = 2
      vim.opt.termguicolors = true
      vim.cmd.colorscheme("catppuccin")

      vim.lsp.enable({ "nixd", "lua_ls", "gopls", "rust_analyzer" })
    '';
  };
}
```

When you already maintain a Lua configuration using `lazy.nvim`, you can keep your Lua files in `xdg.configFile."nvim".source` while still supplying LSP binaries via `programs.neovim.extraPackages` and disabling `mason.nvim`. Note that `lazy-lock.json` requires a writable `~/.config/nvim` if you run `:Lazy update`; either link individual files or use `lib.file.mkOutOfStoreSymlink` during active editor iteration.

### Helix

Helix (`programs.helix`) bundles tree-sitter grammars and has built-in LSP client support without an external plugin manager, making it straightforward to configure declaratively:

```nix
{ pkgs, ... }:
{
  programs.helix = {
    enable = true;
    settings = {
      theme = "catppuccin_mocha";
      editor = {
        line-number = "relative";
        cursorline = true;
        lsp.display-messages = true;
      };
    };
    languages.language = [
      {
        name = "nix";
        auto-format = true;
        formatter.command = "${pkgs.nixfmt-rfc-style}/bin/nixfmt";
      }
    ];
    extraPackages = with pkgs; [
      nixd
      marksman
    ];
  };
}
```

### VS Code

For VS Code, `programs.vscode` manages extensions and `settings.json` declaratively. Because `programs.vscode` writes `settings.json` as a read-only symlink into `/nix/store`, toggling settings in the GUI fails unless you leave `userSettings` unmanaged or use `mutableExtensionsDir = false`:

```nix
{ pkgs, ... }:
{
  programs.vscode = {
    enable = true;
    mutableExtensionsDir = false;
    profiles.default = {
      extensions = with pkgs.vscode-extensions; [
        jnoortheen.nix-ide
        mkhl.direnv
        esbenp.prettier-vscode
      ];
      userSettings = {
        "editor.formatOnSave" = true;
        "nix.enableLanguageServer" = true;
        "nix.serverPath" = "${pkgs.nixd}/bin/nixd";
      };
    };
  };
}
```

## Git and SSH Client Defaults

Shell and editor workflows depend on consistent Git and SSH configuration. Home Manager's `programs.git` and `programs.ssh` generate `~/.config/git/config` and `~/.ssh/config` cleanly without exposing private keys in `/nix/store`:

```nix
{ ... }:
{
  programs.git = {
    enable = true;
    userName = "Alice";
    userEmail = "alice@example.org";
    delta.enable = true;
    extraConfig = {
      init.defaultBranch = "main";
      pull.rebase = true;
      push.autoSetupRemote = true;
      rerere.enabled = true;
    };
  };

  programs.ssh = {
    enable = true;
    matchBlocks = {
      "github.com" = {
        hostname = "github.com";
        user = "git";
        identityFile = "~/.ssh/id_ed25519";
      };
    };
  };
}
```

## Common Failure Modes and Diagnostics

| Symptom | Root Cause | Resolution |
|---|---|---|
| `compinit: insecure directories` on Zsh startup | `/nix/store` completion directories are owned by `root` or build users | Set `ZSH_DISABLE_COMPFIX=true` before `compinit` (`lib.mkOrder 500`) |
| `mason.nvim` LSP binary fails with `No such file or directory` | Dynamically linked FHS binary expects `/lib64/ld-linux-x86-64.so.2` | Remove `mason.nvim` and declare LSP packages in `programs.neovim.extraPackages` |
| `home.sessionVariables` missing in Wayland GUI apps | Graphical session started without sourcing login shell profile | Ensure display manager or session wrapper sources `/etc/profiles/per-user/$USER/etc/profile.d/hm-session-vars.sh` |
| Slow Zsh startup (>300ms) | `compinit` regenerating `~/.zcompdump` or running `atuin`/`starship` multiple times | Point `completionInit` cache to `$XDG_CACHE_HOME/zsh/zcompdump` and verify `enableZshIntegration` is not duplicated manually |
| VS Code refuses to save UI setting changes | `userSettings` symlink points to read-only `/nix/store` | Edit settings in Nix and rebuild, or omit `userSettings` if mutable GUI edits are required |

Verify generated shell startup and PATH resolution directly after `nixos-rebuild switch`:

```bash
# Measure Zsh startup time
time zsh -i -c exit

# Confirm Neovim sees wrapped Nix LSP binaries
nvim --headless +'lua print(vim.fn.exepath("nixd"))' +qa
```
