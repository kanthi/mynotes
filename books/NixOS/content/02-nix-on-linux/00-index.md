---
title: Nix on Linux — Fedora bridge path
---

# Nix on Linux — Fedora bridge path

Running Nix on an existing Linux distribution gives you reproducible developer shells, pinned CLI tooling, and declarative user environments without replacing the host kernel, bootloader, systemd, or distro package manager. Using Fedora (Workstation, Server, or Atomic/Silverblue) as the host OS separates **system-level hardware and distro plumbing** from **portable developer and user-space environments**.

## Architecture on a Fedora host

On a standard Linux host, Nix installs into `/nix` and runs a privileged background builder (`nix-daemon.service`) managed by the host's `systemd`:

- **`/nix/store`**: Immutable, content-isolated package store owned by `root` and written only by `nix-daemon`.
- **`nix-daemon.service`**: Executes builds in unprivileged `nixbld*` user namespaces without touching `/usr`.
- **Host OS boundary**: Fedora continues to manage the kernel, `systemd`, `NetworkManager`, `firewalld`, `SELinux`, display servers, and hardware drivers via `dnf` or `rpm-ostree`.
- **User-space layer**: `nix develop`, `nix shell`, and standalone Home Manager manage compilers, language toolchains, dotfiles, and CLI utilities inside `/nix/store` and `~/.local/state/nix`.

> [!IMPORTANT]
> Never use Nix to replace core host-integrated components (kernel modules, `systemd`, PAM, `glibc` for host services, or display-driver kernel interfaces) on a non-NixOS distribution. Keep the boundary clean: Fedora owns the machine; Nix owns projects and user tooling.

## Chapter map

| Chapter | Scope |
| :--- | :--- |
| [Why Nix on Linux](01-why-nix-on-linux.md) | Value proposition, isolation boundaries, and when a bridge host beats full NixOS |
| [Fedora 44 install](02-fedora-44-install.md) | Installing Nix with SELinux-compatible installers and verifying `nix-daemon` |
| [Store, profiles, and GC](03-store-profiles-and-gc.md) | Managing `/nix/store` disk usage, user profiles, and `nix-collect-garbage` |
| [Chroot stores without root](03b-chroot-stores-without-root.md) | Running Nix in restricted environments without root privileges or `/nix` |
| [Daily CLI and devShells](04-daily-cli-and-devshells.md) | Flakes, `nix develop`, `direnv`, and `nix-direnv` workflows |
| [nix-shell shebang scripts](04b-nix-shell-shebang-scripts.md) | Writing portable, self-contained executable scripts with pinned dependencies |
| [Home Manager standalone](05-home-manager-standalone.md) | Declarative dotfiles and user packages without NixOS |
| [DNF and Nix coexistence](06-dnf-and-nix-coexistence.md) | `PATH` precedence, OpenGL/Vulkan (`nixGL`), and avoiding library collisions |
| [SELinux, Atomic, and ops](07-selinux-atomic-and-ops.md) | Handling SELinux contexts, Fedora Silverblue/Atomic `/nix` mounts, and upgrades |
| [Bridge to NixOS](08-bridge-to-nixos.md) | Extracting your standalone Home Manager and flake inputs into a NixOS host config |

## Ownership matrix: Fedora vs. Nix

| Component | Owned by Fedora (`dnf` / `rpm-ostree`) | Owned by Nix / Home Manager |
| :--- | :--- | :--- |
| Kernel, initramfs, bootloader | Yes | No |
| `systemd` system units & `firewalld` | Yes | No |
| GPU drivers & Mesa/Vulkan ICDs | Yes | No (wrap Nix GUI apps with `nixGL` if needed) |
| Language toolchains (`go`, `rust`, `python`, `node`) | No | Yes (per-project `devShells`) |
| Daily CLI tools (`ripgrep`, `jq`, `neovim`, `tmux`) | No | Yes (standalone Home Manager) |
| Shell config & dotfiles (`.zshrc`, `git`, `ssh`) | No | Yes (Home Manager) |

## Pre-flight verification on an installed host

After completing installation, confirm the daemon, SELinux mode, and Nix evaluator are healthy before building project flakes:

```bash
# Verify nix-daemon is active and socket is reachable
systemctl is-active nix-daemon.service

# Run built-in diagnostics (checks store permissions, substituters, and PATH)
nix doctor

# Confirm SELinux is enforcing without blocking nix-daemon
getenforce
```

## Common bridge-host pitfalls

- **GPU-accelerated Nix GUI apps failing on non-NixOS**: Nix-built OpenGL/Vulkan binaries look for drivers inside `/nix/store` rather than Fedora's `/usr/lib64`. Install GUI apps via Fedora (`dnf`/Flatpak) or wrap Nix GUI binaries with `nixGL`.
- **`PATH` ordering surprises**: If `/usr/bin` precedes `~/.nix-profile/bin` in `PATH`, Fedora's older system binaries shadow Nix-managed tools. Verify shell initialization order in `/etc/profile.d/nix.sh` and Home Manager's `sessionVariables`.
- **SELinux denials on `/nix` after upgrades**: Restoring or migrating `/nix` across filesystems can drop SELinux file contexts. Always verify `ausearch -m avc -ts recent` if `nix-daemon` fails to start after a host upgrade.
