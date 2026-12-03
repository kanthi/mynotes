---
title: Arch Linux and the Rolling Model
---

# Arch Linux and the Rolling Model

Arch Linux implements a single-head curated rolling release: there are no release branches, no feature freezes, and no security backporting queues. Every package in `core`, `extra`, and `multilib` tracks the latest stable upstream release, rebuilt directly against the current shared library tree and delivered to users as a continuous stream.

## Repository Architecture and Staging Workflow

Since migrating its packaging infrastructure from Subversion to GitLab and `pkgctl`, Arch manages each package in its own Git repository with a `PKGBUILD` and `.SRCINFO`. Updates flow through a staged promotion pipeline:

```text
  Maintainer `pkgctl build` (clean chroot)
         │
         ├──▶ [core-testing] / [extra-testing]  (opt-in QA, ~24–72h soak)
         │
         ├──▶ [staging]  (isolated multi-package SONAME rebuilds)
         │
         ▼
  [core] / [extra] / [multilib]  ──▶  Tier-0/Tier-1 Mirrors  ──▶  pacman -Syu
```

- **`[core]`**: Minimal base system (`linux`, `glibc`, `systemd`, `pacman`, `openssl`) required to boot and install packages.
- **`[extra]`**: All other officially maintained binary packages (~14,000+ packages; `[community]` was merged into `[extra]` in 2023).
- **`[core-testing]` / `[extra-testing]`**: Staging repositories where new kernel, `glibc`, `mesa`, and `systemd` builds undergo real-world hardware testing before promotion.
- **`[staging]`**: Hidden from normal users; used exclusively when a major runtime or library (Python `3.13` -> `3.14`, ICU, Boost, Perl) requires rebuilding hundreds of dependent packages together before atomic promotion.

## Why Partial Upgrades Break Rolling Systems

In a rolling distribution without symbol-versioned backports, **partial upgrades are unsupported**. Running `pacman -Sy <package>` (syncing the repository database and installing a single new package without `-u` upgrading the rest of the system) creates immediate ABI skew.

Consider what happens when a user installs a newly built `curl` without upgrading `openssl`:

1. The repository's `curl` was compiled against `libssl.so.3` (or a newer `OPENSSL_3.4.0` symbol version) present in the current `[core]`.
2. The user's local `/usr/lib/libssl.so.3` is from an older build.
3. `pacman` extracts the new `curl` binary, and execution immediately fails with:
   `curl: /usr/lib/libssl.so.3: version 'OPENSSL_3.4.0' not found (required by /usr/lib/libcurl.so.4)`

> [!CAUTION]
> Never run `pacman -Sy <pkg>` on a rolling system or inside a Dockerfile/CI layer without `-Syu`. Always synchronize the package database and upgrade the full system in one transaction (`pacman -Syu <pkg>`).

## SONAME Rebuild Pipelines and Linkage Auditing

Because Arch does not keep old shared library versions alongside new ones (outside rare `compat` packages), every SONAME bump requires rebuilding all reverse dependencies in `[staging]` before moving them to `[core]`/`[extra]`.

Maintainers and end users detect missed rebuilds or broken AUR packages by scanning ELF `DT_NEEDED` headers across `/usr/bin` and `/usr/lib` using `ldd` or `readelf` (the mechanism behind `rebuild-detector`'s `checkrebuild`):

```python
#!/usr/bin/env python3
import os
import subprocess
from pathlib import Path

SEARCH_DIRS = ["/usr/bin", "/usr/lib"]
broken: list[tuple[str, list[str]]] = []

for base in SEARCH_DIRS:
    for root, _, files in os.walk(base):
        for name in files:
            path = Path(root) / name
            if path.is_symlink() or not os.access(path, os.X_OK):
                continue
            # Check ELF magic bytes without spawning a process for scripts
            try:
                with path.open("rb") as f:
                    if f.read(4) != b"\x7fELF":
                        continue
            except OSError:
                continue

            res = subprocess.run(
                ["ldd", str(path)],
                capture_output=True,
                text=True,
                check=False,
            )
            missing = [
                line.strip()
                for line in res.stdout.splitlines()
                if "=> not found" in line
            ]
            if missing:
                broken.append((str(path), missing))

for binary, libs in broken:
    print(f"BROKEN: {binary}")
    for lib in libs:
        print(f"  {lib}")
```

In production CI, `pkgctl repo` and `find-libdeps` / `sodepends` inspect ELF `DT_NEEDED` entries at package build time so `pacman` records explicit `.so` dependencies (`depends=('libssl.so=3-64')`) rather than relying solely on package names.

## ALPM Hooks, Kernel Upgrades, and Rollback Mechanics

`pacman` executes declarative **libalpm hooks** (`/usr/share/libalpm/hooks/` and `/etc/pacman.d/hooks/`) at `PreTransaction` and `PostTransaction` boundaries. Hooks deduplicate expensive triggers—for example, running `mkinitcpio -P`, `systemd-hwdb update`, or `fc-cache` once at the end of a 200-package upgrade rather than per package.

A critical operational hazard in rolling upgrades is **in-place kernel module replacement**: upgrading the `linux` package removes `/usr/lib/modules/$(uname -r)` on disk while the old kernel is still running. Until reboot, loading a previously unloaded kernel module (such as `vfat`, `usb_storage`, or `wireguard`) fails with `modprobe: FATAL: Module ... not found in directory`.

Mitigate this with two standard practices:

1. **Pre-transaction snapshot hook** (`snap-pac` on Btrfs or LVM thin snapshots) so a failed `mkinitcpio` or `glibc` transition can be rolled back at the bootloader menu.
2. **Arch Linux Archive (ALA)** for deterministic point-in-time rollbacks or reproducible container builds, pinning `/etc/pacman.d/mirrorlist` to an exact UTC date:

```ini
# /etc/pacman.d/mirrorlist pinned to a known-good snapshot date
Server = https://archive.archlinux.org/repos/2026/11/15/$repo/os/$arch
```

To downgrade a single broken package cleanly from local cache or ALA, `pacman -U /var/cache/pacman/pkg/<pkg>.pkg.tar.zst` verifies dependencies against the installed tree.

## Common Rolling-Model Failure Modes

- **Mirror sync lag (`lastsync` skew)**: Pulling from a Tier-2 mirror mid-sync yields `404 Not Found` because `core.db` references `linux-6.12.4-1` while the tarball has not finished rsyncing. Prefer mirrors sorted by recent `lastsync` status or `reflector --latest 10 --sort rate`.
- **`.pacnew` configuration drift**: When a package updates `/etc/mkinitcpio.conf` or `/etc/pacman.conf` and local edits exist, `pacman` writes `<file>.pacnew` instead of overwriting. Ignoring `.pacnew` files (checked via `pacdiff`) leaves systems with deprecated hooks or missing `systemd` initramfs presets.
- **Manual intervention notices**: Rare filesystem transitions (such as `/usr/sbin` merges or `firmware` directory splits) cannot be solved by `pacman` conflict resolution alone and require reading `archlinux.org/news` RSS feeds before running `pacman -Syu` on unattended hosts.
- **Unattended auto-upgrades**: Running `pacman -Syu --noconfirm` in a cron job without snapshot rollback or `.pacnew` auditing risks leaving an unbootable initramfs if `/boot` ESP space fills up mid-transaction.
