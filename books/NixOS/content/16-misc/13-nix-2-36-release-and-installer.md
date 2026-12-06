# Nix 2.36 and the official installer

Installing Nix on Linux and macOS historically relied on a monolithic shell script (`install-nix.sh`) that struggled with SELinux contexts, macOS APFS volume updates, and partial-failure cleanup. Pairing modern Nix 2.36 releases with the Rust-based official installer (`nix-installer`) replaces ad-hoc shell mutations with an explicit plan-and-receipt model, deterministic daemon setup, and clean uninstallation.

## Nix 2.36 capabilities and compatibility

Nix 2.36 builds on the 2.24–2.3x series with improvements across evaluator diagnostics, store daemon security, and CLI ergonomics:

- **Consistent unified CLI**: `nix build`, `nix eval`, `nix develop`, `nix shell`, and `nix store` share standardized `--json` output, `--log-format bar-with-logs`, and `--offline` / `--refresh` cache controls when `experimental-features = nix-command flakes` is enabled.
- **Store and daemon protocol hardening**: Improved validation of client-supplied build parameters, stricter separation between `trusted-users` and `allowed-users`, and cleaner handling of `auto-allocate-uids` with Linux cgroups (`use-cgroups = true`) for per-build resource accounting.
- **Evaluator diagnostics**: Clearer stack traces and profiling flags (`--eval-profiler flamegraph`) that pinpoint slow attribute evaluations without external instrumentation.

Verify the installed client and daemon versions match after upgrading:

```bash
nix --version
nix store ping --store daemon
```

For version-specific NixOS upgrade steps, see [current Nix and NixOS](01-current-nix-and-nixos.md) and [upgrade planning](../08-internals/10-upgrade-planning.md).

## The official installer architecture

Unlike the legacy bash installer, the Rust-based `nix-installer` separates **planning** (inspecting the host OS, init system, SELinux policy, and existing `/nix` state) from **execution** (applying discrete, reversible actions) and writes an idempotent receipt to `/nix/receipt.json`.

### Planning and installing

Inspect the exact changes the installer will make before touching the filesystem:

```bash
curl --proto '=https' --tlsv1.2 -sSf -L https://install.determinate.systems/nix | sh -s -- plan
```

Run the non-interactive installation:

```bash
curl --proto '=https' --tlsv1.2 -sSf -L https://install.determinate.systems/nix | sh -s -- install --no-confirm
```

To install with upstream Nix defaults or custom `nix.conf` flags (for example, enabling `ca-derivations` or adding a private binary cache):

```bash
curl --proto '=https' --tlsv1.2 -sSf -L https://install.determinate.systems/nix | sh -s -- install \
  --extra-conf "trusted-users = root @wheel" \
  --extra-conf "extra-experimental-features = nix-command flakes" \
  --no-confirm
```

### What the installer configures per platform

| Platform | `/nix` storage | Daemon supervision | Security / OS integration |
| :--- | :--- | :--- | :--- |
| **Linux (systemd)** | Directory `/nix` (or bind mount) | `nix-daemon.socket` + `nix-daemon.service` | `nixbld` users (UIDs 30001–30032), SELinux `restorecon` on Fedora/RHEL |
| **macOS (Darwin)** | Dedicated encrypted APFS volume mounted at `/nix` | `launchd` plist (`org.nixos.nix-daemon`) | `/etc/synthetic.conf` + `/etc/fstab` UUID mount surviving macOS upgrades |
| **Containers (no systemd)** | Directory `/nix` | Single-user (`--no-start-daemon`) or manual `nix-daemon` | `sandbox = false` when unprivileged namespaces are unavailable |

### Repairing and uninstalling

Because every step is recorded in `/nix/receipt.json`, `nix-installer` can repair a broken `/nix` mount or remove Nix completely without leaving orphaned users or `/etc/fstab` entries:

```bash
# Re-apply mount points, launchd/systemd units, and SELinux labels after an OS upgrade
sudo /nix/nix-installer repair

# Cleanly remove Nix, daemon units, build users, and the APFS /nix volume
sudo /nix/nix-installer uninstall
```

## Multi-user daemon and `auto-allocate-uids`

On multi-user Linux hosts, `nix-daemon` runs as `root` and drops privileges for each build to a dedicated build user (see [the store daemon](../08-internals/03-store-daemon.md)).

### Static `nixbld` pool vs dynamic UIDs

- **Static `nixbld1`..`nixbld32`**: Default on standard Linux distributions. If `max-jobs` exceeds 32 concurrent builds, Nix queues additional builds until a `nixbld` slot frees up.
- **`auto-allocate-uids = true`**: Eliminates the fixed 32-user pool by allocating ephemeral UIDs in the `872415232`–`1006632959` range per build, paired with `use-cgroups = true` so systemd tracks and cleans up every build's cgroup processes on cancellation.

Enable dynamic UIDs and cgroups on NixOS:

```nix
{
  nix.settings = {
    experimental-features = [ "nix-command" "flakes" "auto-allocate-uids" "cgroups" ];
    auto-allocate-uids = true;
    use-cgroups = true;
  };
}
```

## Failure modes and recovery

- **macOS `/nix` disappears after a major macOS point update**: Apple OS updates occasionally reset `/etc/synthetic.conf` or fail to mount the APFS `Nix Store` volume early in boot. Run `sudo /nix/nix-installer repair` to restore the synthetic link and `launchd` mount unit without losing `/nix/store` contents.
- **Leftover legacy install blocking `nix-installer`**: If a previous bash `install-nix.sh` run failed halfway, leftover `nixbld*` users, `/etc/nix/nix.conf`, or shell profile hooks in `/etc/bashrc` cause `nix-installer` to abort rather than overwrite unknown state. Remove the leftover `/etc/nix`, `/nix`, and `nixbld` entries (or back up `/etc/nix/nix.conf`) before re-running `nix-installer install`.
- **SELinux `Permission denied` on `nix-daemon.socket`**: On Fedora, RHEL, or CentOS Stream, copying `/nix` manually without labeling breaks `systemd` socket activation. Verify labels with `ls -Z /nix/var/nix/daemon-socket/` and run `sudo /nix/nix-installer repair` or `restorecon -RF /nix`.
- **Client/daemon version skew on NixOS**: Invoking a newer `nix` binary from `nix shell nixpkgs#nix` against an older system `nix-daemon` can fail if experimental protocol features are missing on the daemon side. Keep `nix.package` aligned with your target Nix version in NixOS configuration and run `nixos-rebuild switch` to restart `nix-daemon`.
