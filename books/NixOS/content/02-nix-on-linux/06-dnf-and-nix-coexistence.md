---
title: dnf and Nix coexistence
---

# dnf and Nix coexistence

Running Nix on Fedora gives you two package managers with fundamentally different contracts: `dnf` mutates `/usr` and `/etc` in lockstep with the host kernel, SELinux policy, and PAM stack, while Nix builds isolated, content-addressed dependency graphs under `/nix/store`. Coexistence works reliably when each layer has a strict ownership boundary and neither tries to satisfy the other's dynamic linking assumptions.

## Ownership boundaries: dnf vs Nix

Assigning a package to the wrong layer causes subtle runtime failures—broken GPU acceleration, PAM authentication lockouts, or `dnf` itself failing because a system Python dependency was shadowed.

| Layer | Owner | Examples | Why |
|-------|-------|----------|-----|
| Kernel, initrd, firmware | `dnf` | `kernel`, `linux-firmware`, `dracut` | Tightly coupled to `/boot`, GRUB/BLS, and hardware probing |
| System security & auth | `dnf` | `systemd`, `pam`, `polkit`, `selinux-policy`, `sudo`, `openssh-server` | Requires host `/etc/pam.d`, UID/GID database, and SELinux file contexts |
| Networking & virtualization | `dnf` | `NetworkManager`, `firewalld`, `podman`, `libvirt`, `qemu-kvm` | Integrates with D-Bus system bus, nftables, and cgroups v2 |
| Desktop & GPU drivers | `dnf` / Flatpak | GNOME/KDE, `mesa-*`, `nvidia-driver`, `pipewire`, browsers | Needs exact host kernel DRM/KMS ABI and Mesa DRI modules |
| CLI tools & personal dotfiles | Nix / Home Manager | `ripgrep`, `fd`, `jq`, `neovim`, `tmux`, `git`, `starship` | Self-contained ELF binaries; zero coupling to host `/usr/lib64` |
| Project compilers & SDKs | Nix (`devShell`) | `gcc`, `rustc`, `go`, `nodejs`, `python3`, `terraform`, `kubectl` | Per-project pinned versions via `flake.nix` without polluting `/usr` |

> [!IMPORTANT]
> Never install `systemd`, `sudo`, `glibc`, or kernel-coupled daemons via Nix on Fedora expecting them to replace the host's `/usr/bin` equivalents. Nix binaries are compiled against Nix's own `glibc` and do not read Fedora's `/etc/pam.d` or SELinux policy rules in the same way.

## Why dynamic linking breaks across the boundary

Fedora binaries and Nix binaries use different ELF interpreters (`PT_INTERP`) and shared library search paths:

```text
Fedora binary (/usr/bin/curl)
  INTERP: /lib64/ld-linux-x86-64.so.2
  libs:   /usr/lib64/libssl.so.3 (Fedora OpenSSL, system CA bundle)

Nix binary (/nix/store/...-curl/bin/curl)
  INTERP: /nix/store/...-glibc-2.40/lib/ld-linux-x86-64.so.2
  RPATH:  /nix/store/...-openssl-3.x/lib:/nix/store/...-zlib-1.3/lib
```

Because each Nix binary hardcodes its exact `/nix/store` `RPATH`, it normally ignores `/usr/lib64`. Trouble starts when an environment variable overrides that isolation:

- Setting `LD_LIBRARY_PATH=/usr/lib64` or `LD_LIBRARY_PATH=/nix/store/.../lib` globally in `~/.bashrc` forces the dynamic linker to load mismatched `glibc` or `libstdc++` versions, crashing both `dnf` and Nix tools with `version 'GLIBC_2.xx' not found`.
- Setting `PKG_CONFIG_PATH` globally leaks Nix headers into `rpmbuild` or host C builds (and vice versa). Keep `PKG_CONFIG_PATH`, `CC`, and `LDFLAGS` scoped strictly inside `nix develop` shells (see [Daily CLI and devShells](04-daily-cli-and-devshells.md)).

Verify which dynamic linker a binary uses at any time with `ldd` or `readelf`:

```bash
readelf -l "$(which jq)" | grep interpreter
```

## Controlling PATH precedence

By default, Fedora's `/etc/profile.d/nix.sh` and Home Manager's profile scripts add `~/.nix-profile/bin` and `/nix/var/nix/profiles/default/bin` to `PATH`.

Check your effective resolution order:

```bash
echo "$PATH" | tr ':' '\n'
type -a python3 gcc git
```

### Safe precedence rules

1. **Daily interactive shell**: Putting `~/.nix-profile/bin` ahead of `/usr/bin` is safe *only* for leaf user tools (`git`, `nvim`, `jq`, `ripgrep`) that you intentionally manage via Home Manager.
2. **Avoid putting `python3`, `gcc`, or `perl` in your global user profile**: Fedora system scripts (`dnf`, `firewall-cmd`, `semanage`) use `#!/usr/bin/python3`, which bypasses `PATH`, but third-party scripts using `#!/usr/bin/env python3` will pick up Nix's `python3` if it is on `PATH` and fail on missing Fedora bindings like `gi` or `rpm`. Keep language toolchains in project `devShell`s (`nix develop` or `direnv`) instead of `home.packages`.
3. **Systemd services**: System units spawned by PID 1 inherit a minimal `PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin` and never see `~/.nix-profile/bin`, protecting host services from user-space overrides.

## GUI applications, OpenGL, and Vulkan

Nix-built graphical applications (such as `alacritty`, `ghostty`, `blender`, or `mpv`) fail on Fedora when they attempt to load hardware-accelerated OpenGL/Vulkan drivers:

- Nix's `mesa` expects DRI drivers inside `/nix/store/.../lib/dri`, compiled against Nix's `glibc`.
- Fedora's kernel DRM/KMS and proprietary NVIDIA driver (`libGLX_nvidia.so`) live in `/usr/lib64`, compiled against Fedora's `glibc`.
- Loading Fedora's `libGLX_nvidia.so` into a Nix `glibc` process frequently causes `libEGL warning: DRI2: failed to authenticate` or segfaults on mismatched `glibc` symbols.

Practical options on Fedora:

- **Recommended**: Install GUI applications (terminals, browsers, media players, IDEs) via Fedora `dnf` or Flathub Flatpak, and use Nix for everything inside the terminal and project `devShell`s.
- **If you must run a Nix GUI binary**: Wrap it with `nixGL` (`nix run --impure github:nix-community/nixGL -- nixGLIntel <app>` or `nixGLNvidia <app>`) so the wrapper injects compatible Mesa/NVIDIA driver paths for that single process only.

## Terminfo, locales, and SSL certificates

Three cross-boundary details commonly trip up mixed Fedora + Nix workflows:

- **Terminfo**: If you run a newer terminal via Flatpak or Nix (e.g., `TERM=xterm-ghostty` or `TERM=wezterm`), Fedora's `/usr/share/terminfo` may lack that entry, causing `ssh` or `sudo` to fall back to dumb-terminal behavior. Install the matching `*-terminfo` RPM via `dnf` or copy the compiled terminfo entry to `~/.terminfo/`.
- **SSL certificates**: Fedora stores its trust bundle in `/etc/pki/tls/certs/ca-bundle.crt`. Nix packages built in `nixpkgs` look at `NIX_SSL_CERT_FILE` (set by `/etc/profile.d/nix.sh` to `/etc/pki/tls/certs/ca-bundle.crt` on Fedora). If `curl` or `git` installed via Nix reports `SSL certificate problem: unable to get local issuer certificate`, verify `echo "$NIX_SSL_CERT_FILE"` points to an existing readable bundle.
- **Locales**: If Nix binaries print `warning: setlocale: LC_ALL: cannot change locale`, ensure `LOCALE_ARCHIVE` is exported in your shell or Home Manager config (Home Manager's `targets.genericLinux.enable = true;` handles this automatically via `glibcLocales`).

## Failure modes and troubleshooting

| Failure | Cause | Resolution |
|---------|-------|------------|
| `dnf` or system script fails with `ModuleNotFoundError` | `LD_LIBRARY_PATH` or `PYTHONPATH` exported globally in shell rc | Remove global `LD_*` / `PYTHON*` exports; isolate them inside `nix develop` |
| `sudo` or `ssh` rejects password when invoked from Nix binary | Nix-installed `openssh` or `sudo` lacks Fedora PAM/SELinux integration | `sudo dnf install openssh-clients`; remove `openssh`/`sudo` from `home.packages` |
| `GLib-GIO-ERROR` or `Failed to create OpenGL context` | Nix GUI app cannot load Fedora host Mesa/NVIDIA DRI drivers | Install the GUI app via `dnf`/Flatpak, or wrap with `nixGL` |
| `nix` command works in terminal, missing in `sudo` | `sudo` resets `PATH` via `secure_path` in `/etc/sudoers` | Run `nix` as your unprivileged user (multi-user `nix-daemon` handles store writes); do not wrap `nix` in `sudo` |
| `SSL: CERTIFICATE_VERIFY_FAILED` in Nix `python`/`curl` | `NIX_SSL_CERT_FILE` unset in non-login shell or container | Export `NIX_SSL_CERT_FILE=/etc/pki/tls/certs/ca-bundle.crt` |

Next: harden the setup for Enforcing SELinux, Atomic/bootc Fedora variants, and day-2 store maintenance in [SELinux, Atomic, and day-2 ops](07-selinux-atomic-and-ops.md).
