---
title: Packages and programs
---

# Packages and programs

On NixOS, installing software into the global environment happens through three distinct mechanisms: `environment.systemPackages`, `programs.<name>.enable`, and `services.<name>.enable`. Choosing the wrong mechanism leaves missing PAM modules, unregistered `/etc/shells` entries, unconfigured wrappers, or broken setuid binaries.

## `environment.systemPackages` vs `programs.*` vs `services.*`

| Mechanism | What It Creates | When to Use |
| :--- | :--- | :--- |
| `environment.systemPackages` | Symlinks binaries/manpages into `/run/current-system/sw` | Stateless CLI tools (`ripgrep`, `jq`, `curl`, `htop`) |
| `programs.<name>.enable` | Package + `/etc` config + PAM/udev/setuid wrappers + `/etc/shells` | Tools needing OS integration (`zsh`, `gnupg`, `mtr`, `nix-ld`, `git`) |
| `services.<name>.enable` | Package + systemd units + system user + `/var/lib` state | Background daemons (`openssh`, `postgresql`, `caddy`, `prometheus`) |

```nix
{ pkgs, ... }:

{
  # Stateless CLI utilities only
  environment.systemPackages = with pkgs; [
    curl
    jq
    ripgrep
    tmux
    tree
  ];

  # Programs that require system-level hooks or wrappers
  programs.zsh.enable = true;
  programs.mtr.enable = true; # Registers setuid/capabilities wrapper in /run/wrappers/bin
  programs.gnupg.agent = {
    enable = true;
    enableSSHSupport = true;
  };
}
```

> [!IMPORTANT]
> Putting `pkgs.mtr` or `pkgs.wireshark` in `environment.systemPackages` installs the binary without network-capture capabilities (`CAP_NET_RAW`), causing permission errors at runtime. Enabling `programs.mtr.enable = true;` or `programs.wireshark.enable = true;` generates the required wrapper under `/run/wrappers/bin`.

### Why `nix-env -iA` is an anti-pattern on NixOS

Avoid imperative `nix-env -i` or `nix profile install` for host tools. Imperatively installed packages live in per-user profile generations outside `flake.lock`, silently shadow system packages on `$PATH`, and drift out of sync with `nixos-rebuild`. Keep host-wide tools in `environment.systemPackages`, per-user tools in [Home Manager](../04-home-and-flake-layout/03-home-manager.md), and project-specific toolchains in [devshells](../04-home-and-flake-layout/06-direnv-devshell.md).

## Handling unfree packages and insecure exceptions

By default, `nixpkgs` refuses to evaluate unfree licenses or packages with known CVEs. Never set `nixpkgs.config.allowUnfree = true;` globally unless you genuinely intend to accept any proprietary license pulled in transitively. Instead, use `allowUnfreePredicate` to allowlist exact package names:

```nix
{ lib, ... }:

{
  nixpkgs.config.allowUnfreePredicate = pkg:
    builtins.elem (lib.getName pkg) [
      "nvidia-x11"
      "nvidia-settings"
      "terraform"
    ];
}
```

Similarly, if a legacy package requires `permittedInsecurePackages`, scope it to the exact name and version string (`"openssl-1.1.1w"`) and schedule its removal.

## Running dynamically linked binaries with `programs.nix-ld`

Prebuilt third-party binaries (proprietary CLIs, downloaded language servers, vendor installers) expect a standard FHS dynamic linker at `/lib64/ld-linux-x86-64.so.2`, which does not exist on NixOS. Instead of patching every binary with `patchelf`, enable `programs.nix-ld`:

```nix
{ pkgs, ... }:

{
  programs.nix-ld = {
    enable = true;
    libraries = with pkgs; [
      stdenv.cc.cc.lib
      zlib
      openssl
      curl
    ];
  };
}
```

`programs.nix-ld` provides the `/lib64/ld-linux-x86-64.so.2` shim and exposes `NIX_LD_LIBRARY_PATH` so unpatched binaries resolve shared libraries cleanly without breaking NixOS purity for packaged software.

## Package customization: `.override`, `.overrideAttrs`, and `unstablePkgs`

When a package needs a compile-time flag or a newer version without switching the whole OS off the stable release branch:

1. **Pull a single package from `unstablePkgs`** (passed via `specialArgs` in [Flake-defined hosts](02-flake-host.md)):
   ```nix
   { pkgs, unstablePkgs, ... }:
   {
     environment.systemPackages = [
       pkgs.ripgrep
       unstablePkgs.neovim
     ];
   }
   ```
2. **Override Nix function arguments** with `.override`:
   ```nix
   { pkgs, ... }:
   {
     environment.systemPackages = [
       (pkgs.vim-full.override { python3Support = true; })
     ];
   }
   ```
3. **Override derivation attributes** (version, patches, build flags) with `.overrideAttrs` or an overlay—see [overlays](../04-home-and-flake-layout/09-overlays-light.md).

## Failure modes and diagnostics

- **`cannot execute: required file not found` on a downloaded binary**: The binary's ELF interpreter points to `/lib64/ld-linux-x86-64.so.2`. Verify with `file <binary>` or `patchelf --print-interpreter <binary>`, and enable `programs.nix-ld.enable = true;`.
- **`error: Package '...' has an unfree license`**: Add the package name to `nixpkgs.config.allowUnfreePredicate` (and ensure any separate `import nixpkgs-unstable` in `flake.nix` shares the same predicate if the package comes from `unstablePkgs`).
- **Missing manpages or shell completions**: Setting `documentation.nixos.enable = false;` or stripping `environment.pathsToLink` drops completions. Keep `environment.pathsToLink = [ "/share/zsh" "/share/bash-completion" ];` when using `zsh` or `bash` completions.
- **Stale binary shadows NixOS package**: Run `which -a <cmd>`. If `~/.nix-profile/bin/<cmd>` appears before `/run/current-system/sw/bin/<cmd>`, remove the imperative install with `nix-env -e <pkg>` or `nix profile remove <pkg>`.
