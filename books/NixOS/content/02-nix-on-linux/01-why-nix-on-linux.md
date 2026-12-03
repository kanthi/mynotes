---
title: Why Nix on Linux first
---

# Why Nix on Linux first

Installing Nix on an existing Linux distribution separates reproducible userspace tooling from host OS lifecycle management. The host distribution retains ownership of the kernel, bootloader, PID 1 (`systemd`), hardware drivers, SELinux or AppArmor enforcement, and corporate endpoint agents, while Nix manages an isolated, content-addressed dependency graph under `/nix/store`.

## The operational boundary on a Linux host

On a non-NixOS distribution such as Fedora, Ubuntu, or Debian, Nix operates strictly as a userspace package manager, build sandbox, and environment multiplexer:

| Layer | Host Distribution (`dnf` / `apt`) | Nix on Linux |
| :--- | :--- | :--- |
| Kernel, initramfs, `/boot` | Owned by host | Untouched |
| PID 1 (`systemd`), networking, VPN | Owned by host | Untouched (except `nix-daemon` units) |
| SELinux / AppArmor policy | Owned by host | Must accommodate `/nix` |
| Compilers, CLIs, project SDKs | Global `/usr` (version-locked) | Isolated `/nix/store` closures |
| Per-repo dev environments | Ad-hoc (`venv`, `nvm`, `rustup`) | Declarative `flake.nix` + `flake.lock` |
| Rollback granularity | Package-manager history (best-effort) | Atomic symlink generation switch |

Because `/nix` is self-contained, adopting Nix does not require repartitioning disks, re-enrolling TPM/LUKS keys, or replacing an organization's standard OS image.

> [!NOTE]
> Adding Nix to an existing Linux machine is reversible. Stopping `nix-daemon`, removing the shell profile hooks, and deleting `/nix` restores the host to its pre-Nix state without affecting `/usr`, `/etc` services, or `/boot`.

## Four engineering problems Nix solves immediately

### 1. Eliminating global `/usr` version conflicts

Traditional distribution repositories bind every application to one shared `glibc`, OpenSSL, and Python minor version. Upgrading a single CLI tool or installing a newer compiler toolchain risks breaking system utilities that depend on the host's `/usr/lib64` libraries.

Nix stores each package and every transitive shared library in its own immutable directory keyed by a cryptographic hash of its build inputs:

```text
/nix/store/
├── 7p4q...-openssl-3.3.2/
├── 9k2m...-python3-3.12.8/
└── x8v1...-ripgrep-14.1.1/
```

Two projects on the same host can simultaneously use Python 3.11 with OpenSSL 3.0 and Python 3.13 with OpenSSL 3.4 without `LD_LIBRARY_PATH` hacks or container overhead.

### 2. Pinning polyglot toolchains without container friction

Containers (`podman`, `docker`) isolate filesystems, which complicates IDE integration, SSH agent forwarding, Wayland/X11 sockets, and host filesystem permissions. A Nix `devShell` modifies only environment variables (`PATH`, `PKG_CONFIG_PATH`, `CC`, `CMAKE_PREFIX_PATH`) in the current shell:

```bash
# Enter a pinned toolchain environment directly in the host shell
nix develop
```

Every developer and CI runner evaluating the same `flake.lock` resolves bit-for-bit identical compiler, linter, and formatter versions while still running natively on the host kernel and filesystem.

### 3. Reproducible builds and shared binary caches

When `nix build` compiles a derivation inside its Linux user-namespace sandbox, the build cannot read `/usr/include`, `/etc`, or the network unless fixed-output hashes are declared. Once built, the output closure can be pushed to a binary cache (such as Attic, Cachix, or Harmonia) and pulled by teammates or CI runners running Nix on Linux or NixOS.

### 4. Incremental team onboarding

Teams migrating toward declarative infrastructure can standardize on `flake.nix` for application builds and developer shells long before adopting NixOS on servers or laptops. Engineers learn [store paths and closures](../01-concepts/02-store-and-closures.md), [modern Nix CLI commands](../01-concepts/07-modern-cli.md), and [flakes](../01-concepts/08-flakes-devshell.md) on familiar distributions without risking host boot failures.

## Failure modes unique to Nix on non-NixOS Linux

Running Nix alongside a host distribution introduces boundary conditions that do not exist on NixOS, where the entire userspace shares one `/nix/store`.

### GPU driver and OpenGL/Vulkan ABI mismatches

Nix-built GUI applications link against Nix's `glibc` and Mesa libraries. On Fedora or Ubuntu, hardware-accelerated graphics drivers (especially proprietary NVIDIA drivers or newer host Mesa builds) live in `/usr/lib64` and link against the host's `glibc`. When a Nix binary calls `dlopen()` on a host driver, symbol version mismatches or missing `libstdc++` symbols can cause crashes:

```text
libGL error: MESA-LOADER: failed to open radeonsi: /usr/lib64/dri/radeonsi_dri.so: undefined symbol
```

Workarounds include running GPU-heavy apps via host packages, using `nixGL` wrappers, or keeping GUI workloads on the host while using Nix for CLI, backend, and build toolchains.

### NSS and `glibc` module loading

Host name resolution and user lookups often rely on dynamic NSS modules configured in `/etc/nsswitch.conf` (such as `resolve`, `systemd`, `sss`, or `mdns4_minimal`). A Nix-built binary uses Nix's `glibc`, which will not load incompatible `.so` NSS modules from `/usr/lib64`. Symptoms include DNS resolution falling back unexpectedly or `getent passwd` missing SSSD/LDAP users when invoked from a Nix binary. Running `nscd` (or `nsncd`) on the host provides a stable socket-based IPC boundary that bypasses `dlopen` across `glibc` versions.

### Hardcoded FHS shebangs

Nix builds set `PATH`, `CC`, and interpreter variables in the shell environment, but scripts with hardcoded FHS paths bypass `PATH` entirely:

```bash
# Bypasses Nix devShell and runs the host interpreter:
#!/usr/bin/python3

# Respects Nix devShell PATH:
#!/usr/bin/env python3
```

### SELinux and immutable `/nix` mounts

Distributions with enforcing SELinux (Fedora, RHEL) or read-only root filesystems (Fedora Silverblue/Kinoite) block `nix-daemon` or reject unlabelled binaries under `/nix/store` unless `/nix` has proper SELinux file contexts and a writable mount point. These host-specific requirements are addressed in [Install Nix on Fedora 44](02-fedora-44-install.md) and [SELinux, atomic desktops, and ops](07-selinux-atomic-and-ops.md).

## Verifying the host-Nix separation

On any Linux host with Nix installed, you can inspect the separation between host binaries and Nix closures directly:

```bash
# Confirm host PID 1 and kernel remain host-managed
uname -r
readlink -f /sbin/init

# Inspect dynamic linker of a host binary vs a Nix store binary
ldd /usr/bin/ls | head -n 3
nix shell nixpkgs#ripgrep --command sh -c 'ldd "$(command -v rg)" | head -n 3'
```

Host binaries link against `/lib64/ld-linux-x86-64.so.2`, whereas Nix binaries link exclusively against `/nix/store/...-glibc-.../lib/ld-linux-x86-64.so.2`. That strict RPATH and interpreter separation is what keeps host upgrades and Nix environments from corrupting each other.
