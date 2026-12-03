---
title: SELinux, Atomic, and day-2 ops
---

# SELinux, Atomic, and day-2 ops

Running Nix in production on Fedora requires understanding three operational realities: SELinux mandatory access control over `/nix/store`, immutable root filesystems on Fedora Atomic (Silverblue, Kinoite, Sway Atomic, and `bootc` images), and day-2 storage/cache hygiene so `/nix` does not silently exhaust your root partition.

## SELinux with `/nix`

On Fedora 44+, the official `nix` RPM ships SELinux policy rules tailored for `nix-daemon` and `/nix/store`. Under **Enforcing** mode, every file in `/nix` carries a security context that determines whether `systemd`, `nix-daemon`, and confined user processes may read, execute, or memory-map it.

Inspect the active mode and contexts on `/nix`:

```bash
getenforce
ls -Zd /nix /nix/store /nix/var/nix/daemon-socket
```

### Diagnosing SELinux denials

When a Nix-built binary fails with `Permission denied` or `error while loading shared libraries: cannot open shared object file: Permission denied` despite standard Unix permissions (`0755` / `0644`), check the audit log for AVC (Access Vector Cache) denials:

```bash
sudo ausearch -m avc -ts recent
# Or inspect systemd/setroubleshoot summaries:
journalctl -t setroubleshoot --since "15 minutes ago" --no-pager
```

### Common SELinux failure modes

1. **Systemd service running a Nix binary**: A custom host unit in `/etc/systemd/system/` pointing `ExecStart=` into `/nix/store/.../bin/app` is launched in `init_t` or a confined domain. If `/nix/store` files lack executable library/binary contexts (`bin_t` / `lib_t` / `nix_store_t` depending on policy), `execve` is denied.
   - Verify contexts with `matchpathcon /nix/store` and restore packaged defaults with `sudo restorecon -Rv /nix/var`.
   - Avoid running `restorecon -R /nix/store` indiscriminately if you are using a rootless chroot store (see [Nix without /nix](03b-chroot-stores-without-root.md)), because modifying `xattr` security labels or timestamps on store paths outside a packaged policy can conflict with strict store verification. On a standard Fedora `dnf install nix` host, `restorecon -Rv /nix` aligns with the RPM's `file_contexts` database.
2. **Daemon socket access after manual restore**: Restoring `/nix` from a tarball without `--selinux` (`--xattrs`) leaves `/nix/var/nix/daemon-socket/socket` with `unlabeled_t` or `var_t`, blocking unprivileged clients. Fix with:

```bash
sudo restorecon -Rv /nix/var/nix/daemon-socket
sudo systemctl restart nix-daemon.service
```

> [!CAUTION]
> Never disable SELinux (`SELINUX=disabled`) or leave a workstation permanently in `Permissive` mode just to silence a Nix error. Always inspect `ausearch -m avc` first; if a legitimate Fedora-packaged `nix` policy gap occurs, generate a minimal local module with `audit2allow` only after verifying the exact source/target contexts.

## Nix on Fedora Atomic and `bootc` systems

Fedora Silverblue, Kinoite, Sway Atomic, and `bootc` deployments mount `/` as an immutable OSTree/composefs tree. Because `/` is read-only at runtime, `mkdir /nix` fails directly on `/`, and `/etc` is the only mutable top-level directory alongside `/var`.

### Pattern 1: Bind-mounting `/var/lib/nix` onto `/nix`

OSTree systems allow creating an empty mount point or layering a minimal directory via `systemd` tmpfiles/mount units, or using `/var/lib/nix` (writable) bind-mounted to `/nix` before `nix-daemon.service` starts.

```text
/var/lib/nix  (mutable Btrfs subvolume or xfs/ext4 on /var)
      │
      ▼  nix.mount (systemd bind mount before nix-daemon)
/nix          (visible at standard /nix/store path for binary cache hits)
```

Why `/nix` must still appear at `/nix` (not `/var/lib/nix`): Binary cache substitutes from `cache.nixos.org` are compiled with hardcoded `/nix/store/<hash>-...` paths. A bind mount preserves `/nix/store` at the canonical path while storing actual bytes on `/var`.

Example systemd mount unit `/etc/systemd/system/nix.mount` (paired with an existing `/nix` mountpoint in the image or OSTree commit):

```ini
[Unit]
Description=Bind mount /var/lib/nix to /nix
DefaultDependencies=no
After=local-fs.target
Before=nix-daemon.service nix-daemon.socket

[Mount]
What=/var/lib/nix
Where=/nix
Type=none
Options=bind

[Install]
WantedBy=local-fs.target
```

And a drop-in `/etc/systemd/system/nix-daemon.service.d/override.conf` so the daemon never starts against an unmounted `/nix`:

```ini
[Unit]
RequiresMountsFor=/nix
```

Enable and verify:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now nix.mount nix-daemon.service
findmnt /nix
```

> [!NOTE]
> Always check `/usr/share/doc/nix/README.fedora.md` on your specific Fedora Atomic release; if `/nix` is not pre-created in your base OSTree image, either use `rpm-ostree` / `bootc` Containerfile `RUN mkdir -p /nix` or fall back to rootless `--store` as covered in [Nix without /nix](03b-chroot-stores-without-root.md).

## Day-2 operations and store hygiene

`/nix/store` grows monotonically as you pull `devShell`s, update `flake.lock`, and switch Home Manager generations. Without scheduled maintenance, a 20–50 GB store can silently fill `/` or `/var`.

### Measuring store usage and closure sizes

Identify what is consuming space and which GC roots keep large closures alive:

```bash
# Total store disk usage
df -h /nix/store
du -sh /nix/store

# Top 15 largest single store paths
du -sh /nix/store/* 2>/dev/null | sort -hr | head -n 15

# Full closure size of your active Home Manager profile
nix path-info -Sh ~/.local/state/nix/profiles/home-manager

# List all active GC roots keeping paths alive
ls -la /nix/var/nix/gcroots/auto/
```

### Tuning `/etc/nix/nix.conf`

On a multi-user Fedora workstation, tune `/etc/nix/nix.conf` (or `/etc/nix/nix.custom.conf` if included by Fedora's packaged config) for predictable builds and disk efficiency:

```ini
# Allow wheel/nix users to specify extra substituters or build options
trusted-users = root @wheel

# Use available CPU cores without starving interactive desktop responsiveness
max-jobs = auto
cores = 0

# Hard-link identical files across /nix/store automatically
auto-optimise-store = true

# Keep free space bounds during builds (stop / trigger GC below 2 GiB)
min-free = 2147483648
max-free = 10737418240
```

Restart the daemon after changing `nix.conf`:

```bash
sudo systemctl restart nix-daemon.service
```

### Automated garbage collection and deduplication

Schedule periodic cleanup with a systemd timer so stale `result` symlinks, old Home Manager generations, and expired `direnv` caches are pruned automatically.

First, expire old Home Manager generations (example: keep the last 14 days), then run store GC and hard-link optimization:

```bash
home-manager expire-generations "-14 days"
nix store gc
nix store optimise
```

> [!TIP]
> `result` symlinks created by `nix build` and `.direnv/` directories inside project folders are registered as automatic GC roots in `/nix/var/nix/gcroots/auto/`. `nix store gc` will **not** delete anything reachable from an existing `result` symlink until you delete the symlink itself.

### What to back up (and what not to)

Never back up `/nix/store` in user snapshots or Borg/Restic workstation backups—it is 100% reproducible from `flake.lock` and `cache.nixos.org`.

- **Back up**: `~/.config/home-manager/` (including `flake.lock`), project `flake.nix` + `flake.lock` files, and `/etc/nix/nix.conf`.
- **Exclude from backups**: `/nix/store`, `/nix/var`, and `**/.direnv/`.

## Failure modes and troubleshooting

| Failure | Cause | Resolution |
|---------|-------|------------|
| `nix-daemon` starts with empty store after reboot on Atomic | `nix.mount` ran after `nix-daemon.service` | Add `RequiresMountsFor=/nix` drop-in to `nix-daemon.service` and `Before=nix-daemon.service` to `nix.mount` |
| `error: executing '/nix/store/...': Permission denied` | SELinux label mismatch after manual copy/restore | Run `sudo restorecon -Rv /nix/var` (and `/nix/store` on packaged multi-user setup) |
| Disk full (`ENOSPC`) during `nix develop` or `nix build` | Unpruned `result` symlinks or no `min-free` limit | Remove stale `result` symlinks, run `nix store gc`, and set `min-free` in `nix.conf` |
| `cannot connect to socket at '/nix/var/nix/daemon-socket/socket'` | `nix-daemon` stopped or user lacks group/socket access | Check `systemctl status nix-daemon` and `ausearch -m avc -ts recent` |

Next: take everything you built on Fedora—flakes, `home.nix`, and store workflows—and map it directly into a full NixOS host in [Bridge to NixOS](08-bridge-to-nixos.md).
