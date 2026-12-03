---
title: Install Nix on Fedora 44
---

# Install Nix on Fedora 44

Fedora 44 runs SELinux in `Enforcing` mode by default, uses Btrfs for the root filesystem, and enforces strict systemd unit confinement. A multi-user Nix installation (`nix-daemon`) must create `/nix`, allocate `nixbld` build users, register systemd socket and service units, and apply valid SELinux file contexts so `systemd` and unprivileged shells can execute binaries from `/nix/store`.

## Pre-flight checks on Fedora 44

Before installing Nix, verify that SELinux status, disk space, and unprivileged user namespaces are healthy:

```bash
# Confirm Fedora release and SELinux mode
cat /etc/fedora-release
getenforce

# Confirm at least 15-20 GB free on the filesystem hosting /nix
df -h /

# Confirm unprivileged user namespaces are enabled (should be > 0)
sysctl user.max_user_namespaces
```

> [!NOTE]
> If you plan to put `/nix` on a dedicated Btrfs subvolume or separate partition, create and mount `/nix` **before** running the installer so the installer sets permissions and SELinux labels on the mounted directory rather than the underlying mountpoint.

## Choosing an installer

Two multi-user installation paths are common on Fedora 44:

| Aspect | Determinate Nix Installer | Upstream Nix Installer (`--daemon`) |
| :--- | :--- | :--- |
| Flakes & `nix-command` | Enabled by default | Disabled by default (manual `nix.conf` edit) |
| Fedora SELinux handling | Built-in `fcontext` / labeling rules | May require manual `semanage`/`restorecon` on custom mounts |
| Build users (`nixbld`) | Dynamic/static `nixbld1`..`nixbld32` | `nixbld1`..`nixbld32` |
| Uninstaller | `/nix/nix-installer uninstall` | Manual unit, user, and `/nix` removal |
| Configuration file | Manages `/etc/nix/nix.conf` (user edits go in `nix.custom.conf`) | Manages `/etc/nix/nix.conf` directly |

For Fedora 44 workstations and servers, the Determinate Nix Installer is the lowest-friction path because it pre-configures SELinux labels, enables flakes, and records a manifest for clean removal.

## Multi-user installation with Determinate Nix Installer

Run the installer from a user account with `sudo` privileges:

```bash
curl --proto '=https' --tlsv1.2 -sSf -L https://install.determinate.systems/nix | \
  sh -s -- install
```

Review the proposed plan printed by the installer—creating `/nix`, adding `nixbld` users, writing `/etc/nix/nix.conf`, installing `nix-daemon.service` and `nix-daemon.socket`, and hooking shell startup scripts—then confirm execution.

When the installation finishes, reload your shell environment (or open a new terminal):

```bash
# Source the profile script in the current shell
if [ -e /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh ]; then
  . /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
fi
```

### Upstream installer alternative

If your environment requires the upstream `nixos.org` installer instead, pass `--daemon` and enable flakes manually afterward:

```bash
sh <(curl -L https://nixos.org/nix/install) --daemon
```

Then append `experimental-features = nix-command flakes` to `/etc/nix/nix.conf` and restart `nix-daemon`.

## Post-install configuration

With the Determinate installer, `/etc/nix/nix.conf` is managed by the installer; place local overrides in `/etc/nix/nix.custom.conf`. With the upstream installer, edit `/etc/nix/nix.conf` directly.

A practical workstation and server baseline:

```text
# /etc/nix/nix.custom.conf (Determinate) or /etc/nix/nix.conf (upstream)
experimental-features = nix-command flakes
trusted-users = root @wheel
max-jobs = auto
cores = 0
```

- `trusted-users = root @wheel` allows members of Fedora's `wheel` group to pass `--substituters` or `--extra-trusted-public-keys` on the CLI without daemon rejection.
- `max-jobs = auto` and `cores = 0` let `nix-daemon` parallelize builds across all available CPU cores.

> [!WARNING]
> Adding a user or group to `trusted-users` grants root-equivalent capability via the Nix daemon (for example, importing unsigned NARs or overriding sandbox flags). Grant it only to administrative groups such as `@wheel`.

Restart the daemon after changing configuration:

```bash
sudo systemctl restart nix-daemon.service
```

## Verification and smoke tests

Confirm the daemon, SELinux labels, store health, and flake evaluation all work end-to-end:

```bash
# 1. Verify daemon socket and service
systemctl status nix-daemon.socket nix-daemon.service --no-pager

# 2. Verify CLI version and diagnostic checks
nix --version
nix doctor

# 3. Verify SELinux context on /nix and nix-daemon binary
ls -Zd /nix /nix/store

# 4. Run an ephemeral package from nixpkgs without installing it
nix run nixpkgs#hello
```

`nix doctor` checks store permissions, `nix-daemon` connectivity, and `PATH` ordering. A clean run exits `0` with no warnings.

## Fedora 44 failure modes and fixes

### SELinux AVC denials after moving or mounting `/nix`

If you create a new Btrfs subvolume or mount `/nix` after installation, files under `/nix/store` may carry `unlabeled_t` or `default_t`, causing `systemd` or `nix-daemon` to fail with `Permission denied`.

Check recent denials and restore contexts:

```bash
sudo ausearch -m avc -ts recent
sudo restorecon -RF /nix
```

If `/nix` is on a separate filesystem and `restorecon` does not assign `bin_t` / `lib_t` / `usr_t` properly, see [SELinux, atomic desktops, and ops](07-selinux-atomic-and-ops.md) for persistent `semanage fcontext` equivalence rules.

### `PATH` missing Nix binaries in GUI or non-login shells

Fedora's default `/etc/profile.d/nix-daemon.sh` runs for login shells. Wayland desktop sessions (GNOME/KDE) or terminal emulators launched without `--login` may lack `/nix/var/nix/profiles/default/bin` and `~/.nix-profile/bin` in `PATH`.

Ensure `~/.bashrc` (or `~/.zshrc`) sources the Nix daemon profile if `nix` is not yet in `PATH`, or export `PATH` to the systemd user session via `~/.config/environment.d/10-nix.conf`:

```text
# ~/.config/environment.d/10-nix.conf
PATH=$HOME/.nix-profile/bin:/nix/var/nix/profiles/default/bin:$PATH
```

### `error: experimental Nix feature 'flakes' is disabled`

This occurs when using the upstream installer without adding `experimental-features = nix-command flakes` to `/etc/nix/nix.conf` and restarting `nix-daemon.service`. For one-off commands, pass `--extra-experimental-features 'nix-command flakes'`; permanently, add the setting to `nix.conf` and restart the daemon.

## Clean uninstallation

If you installed via the Determinate Nix Installer, remove Nix, `nix-daemon`, `nixbld` users, SELinux rules, and shell hooks with a single command:

```bash
/nix/nix-installer uninstall
```

For an upstream `--daemon` installation, stop and disable `nix-daemon.socket` and `nix-daemon.service`, remove the `nix-daemon` systemd unit files under `/etc/systemd/system/`, remove the Nix lines from `/etc/bashrc`, `/etc/zshrc`, and `/etc/profile.d/nix.sh`, delete `/etc/nix` and `/nix`, and remove the `nixbld` group and `nixbld1`–`nixbld32` users.
