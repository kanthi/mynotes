---
title: Functional Package Store and Atomic Generations
---

# Functional Package Store and Atomic Generations

Traditional Linux distributions mutate a shared global filesystem (`/usr/bin`, `/usr/lib`, `/etc`) in place. If a package upgrade is interrupted mid-transaction, or if two packages require incompatible versions of the same shared library, the system enters an inconsistent state that is difficult to diagnose and nearly impossible to reverse cleanly. NixOS replaces mutable filesystem mutation with a functional package store and atomic system generations.

![Architecture of the NixOS functional store and atomic generations, where flake.nix evaluates derivations into immutable /nix/store paths linked into versioned system generations with atomic switching via /run/current-system.](../../images/diagram-nixos-store-generations.svg)

## The `/nix/store` Architecture

Every build artifact in NixOS—whether a C library, a kernel, a systemd unit file, or an entire system configuration—is produced by a pure build recipe called a **derivation** (`.drv`). A derivation specifies:

- All source tarballs and patches (by cryptographic hash).
- The exact build script and environment variables.
- Every build-time and runtime dependency (themselves derivations).
- The target system architecture (such as `x86_64-linux` or `aarch64-linux`).

Before executing the build, Nix hashes the complete derivation graph into a 160-bit digest encoded in 32-character Nix base-32, producing an output path of the form:

```text
/nix/store/7a9k2v1m8p4x6q3r5w0y2z4b6c8d0f1g-openssl-3.4.1
```

Because the store path encodes the hash of every input, changing a single compiler flag, patch, or transitive dependency produces a different `/nix/store` path. Multiple versions of `openssl`, `glibc`, or `gcc` coexist side by side without file collisions, and shared library resolution uses explicit `RPATH`/`RUNPATH` entries pointing directly to each binary's exact `/nix/store/<hash>-<pkg>/lib` directory rather than a global `/usr/lib`.

### Build Sandboxing and Immutability

The `nix-daemon` executes every derivation inside an isolated Linux sandbox:

- **Mount namespace**: Only the declared input `/nix/store` paths are bind-mounted read-only into the build chroot; `/usr`, `/bin`, and network configuration files are hidden.
- **Network namespace**: Fixed-output derivations (such as source fetches with a known SHA-256 hash) may access the network; normal builds run in an isolated loopback-only network namespace.
- **User and PID namespaces**: Builds run as unprivileged `nixbld*` users, and once a build succeeds, Nix registers its outputs in the SQLite store database (`/nix/var/nix/db/db.sqlite`) and marks the resulting `/nix/store` tree read-only.

```bash
# Inspect the runtime closure (all transitive store dependencies) of a binary
nix path-info --recursive --size --human-readable "$(readlink -f "$(which systemd-analyze)")"

# Verify integrity of store paths against the Nix database
nix store verify --all
```

> [!NOTE]
> Traditional FHS paths like `/usr/bin/env` and `/bin/sh` are minimized on NixOS. Only `/bin/sh` and `/usr/bin/env` are maintained as symlinks for POSIX script compatibility; dynamically linked binaries embed `/nix/store/...-glibc-.../lib/ld-linux-x86-64.so.2` in their `PT_INTERP` ELF header.

## System Profiles and Atomic Generations

A NixOS system configuration evaluates to a single top-level derivation (`config.system.build.toplevel`) containing:

- `kernel`, `initrd`, and `kernel-modules`
- `sw/` (a symlink farm of all `environment.systemPackages`)
- `etc/` (a declarative tree of symlinks for `/etc`)
- `systemd` and `activate` / `bin/switch-to-configuration` scripts

When you deploy a configuration, Nix links this top-level derivation into `/nix/var/nix/profiles/system-N-link`, updates the `/nix/var/nix/profiles/system` symlink atomically using `rename(2)`, and updates bootloader entries.

```text
/run/current-system -> /nix/store/...-nixos-system-kestrel-26.05
/nix/var/nix/profiles/
├── system -> system-42-link
├── system-40-link -> /nix/store/...-nixos-system-kestrel-26.05
├── system-41-link -> /nix/store/...-nixos-system-kestrel-26.05
└── system-42-link -> /nix/store/...-nixos-system-kestrel-26.05
```

### Activation Modes

`nixos-rebuild` invokes `switch-to-configuration` with one of four operational modes:

| Command | Updates Bootloader | Updates `system` Profile | Applies Live Units & `/etc` |
| :--- | :--- | :--- | :--- |
| `nixos-rebuild switch` | Yes | Yes | Yes (restarts changed systemd units, updates `/run/current-system`) |
| `nixos-rebuild boot` | Yes | Yes | No (takes effect cleanly on next reboot) |
| `nixos-rebuild test` | No | No | Yes (reverts completely on reboot if the system locks up) |
| `nixos-rebuild dry-activate` | No | No | No (prints which units would be stopped, started, or reloaded) |

```bash
# Preview which systemd units will restart before committing a live switch
sudo nixos-rebuild dry-activate --flake .#kestrel-prod

# Test a risky network or firewall change without writing a bootloader entry
sudo nixos-rebuild test --flake .#kestrel-prod
```

## Atomic Rollbacks and Bootloader Integration

Because previous generations remain intact in `/nix/store` and `/nix/var/nix/profiles/`, rolling back is an $O(1)$ symlink swap plus unit reconciliation:

```bash
# List all available system generations with timestamps and kernel versions
sudo nix-env --list-generations --profile /nix/var/nix/profiles/system

# Roll back immediately to the previous generation
sudo nixos-rebuild switch --rollback

# Or switch to a specific known-good generation number
sudo /nix/var/nix/profiles/system-40-link/bin/switch-to-configuration switch
```

If a kernel upgrade or initramfs change prevents the machine from booting, `systemd-boot` or GRUB presents every retained generation at boot time. Selecting generation `N-1` boots the exact kernel, initrd, modules, and `/etc` snapshot from before the broken change.

## Garbage Collection and Store Optimization

Unused generations accumulate disk space in `/nix/store` and kernel/initrd images on the EFI System Partition (`/boot`). Nix tracks liveness through **GC roots** stored under `/nix/var/nix/gcroots/` (including `/run/current-system`, `/run/booted-system`, and every `system-N-link` profile). Any store path unreachable from a GC root is eligible for deletion.

```bash
# Delete generations older than 14 days and collect unreferenced store paths
sudo nix-collect-garbage --delete-older-than 14d

# Deduplicate identical files across store paths using hardlinks
sudo nix store optimise
```

> [!WARNING]
> Running `nix-collect-garbage -d` deletes **all** non-current system generations and updates bootloader entries on the next rebuild. Always leave at least the last few generations or use `--delete-older-than` on production hosts so a hardware or service regression retains a boot-time fallback.

### Common Failure Modes

- **EFI System Partition (`/boot`) exhaustion**: Each generation with a different kernel or initramfs copies a kernel and initrd into `/boot/EFI/nixos/`. A 512 MiB ESP can fill up after 10–15 kernel updates, causing `switch-to-configuration` to fail with `No space left on device`. Prune old generations with `nix-collect-garbage --delete-older-than 7d` and run `bootctl status` or `df -h /boot` before major upgrades.
- **Stateful data outside `/nix/store`**: Databases (`/var/lib/postgresql`), container volumes, and user home directories are mutable state, not part of `/nix/store`. Rolling back a NixOS generation reverts binaries and `/etc` configuration, but it does **not** automatically downgrade on-disk database schemas unless you pair it with filesystem snapshots (ZFS/Btrfs) or schema-compatible migrations.
- **Dangling `/run/booted-system` mismatch**: After a kernel upgrade via `nixos-rebuild switch`, `/run/current-system` points to the new generation while `/run/booted-system` still points to the running kernel's generation. Loading new kernel modules before rebooting fails if the running kernel version differs from `$(readlink -f /run/current-system/kernel)`. Reboot or use `nixos-rebuild boot` for kernel updates.
