---
title: How a Release Is Built
---

# How a Release Is Built

A NixOS release—whether a rolling `nixos-unstable` channel bump or a stable branch such as `nixos-25.11` or `nixos-26.05`—is a deterministic pipeline that evaluates `nixpkgs`, builds tens of thousands of derivations, runs multi-VM integration tests, signs build artifacts, and atomically advances channel pointers only when every required gate passes.

## The Release Pipeline Architecture

Unlike traditional Linux distributions that assemble binary packages mutably on build servers and compose images from package repositories, NixOS treats the entire distribution—packages, systemd units, kernel modules, documentation, and installation ISOs—as outputs of a single Nix expression graph rooted in `nixpkgs`.

The pipeline is driven by Hydra (Nix's continuous build and integration server) evaluating two primary entry points inside the `nixpkgs` repository:

- `nixos/release.nix`: Defines NixOS-specific artifacts, including installation ISOs (`iso_minimal`, `iso_graphical`), virtual machine images, netboot images, the manual, and individual NixOS VM tests.
- `nixos/release-combined.nix`: Combines `nixos/release.nix` with the broader `nixpkgs` package set (`pkgs/top-level/release.nix`) and defines the `tested` aggregate job.

```text
nixpkgs Git Commit
       │
       ▼
┌──────────────────────────┐
│ 1. Hydra / nix-eval-jobs │  Evaluates release-combined.nix -> .drv graphs
└────────────┬─────────────┘
             │
             ▼
┌──────────────────────────┐
│ 2. Distributed Builders  │  Builds packages + QEMU nixosTests (x86_64, aarch64)
└────────────┬─────────────┘
             │
             ▼
┌──────────────────────────┐
│ 3. Binary Cache Upload   │  Compresses NARs, signs .narinfo -> cache.nixos.org
└────────────┬─────────────┘
             │
             ▼
┌──────────────────────────┐
│ 4. Channel Promotion     │  If `tested` succeeds: generates nixexprs.tar.xz
└──────────────────────────┘  and atomically flips channel symlink
```

> [!IMPORTANT]
> The `tested` job is a release-blocking aggregate (`releaseTools.aggregate`). Even if 99.9% of packages build cleanly, a single failing constituent job in `tested` prevents the channel pointer from advancing.

## Stage 1: Evaluation and Jobset Generation

Hydra does not run `nix-build` directly on a single giant expression. Instead, its evaluator walks the attribute set produced by `nixos/release-combined.nix` and emits a list of build jobs, each mapped to a `.drv` store path and a target system (`x86_64-linux`, `aarch64-linux`, `x86_64-darwin`, `aarch64-darwin`).

In modern 2025–2026 Nix infrastructure, parallel evaluation is performed by `nix-eval-jobs`, which forks worker processes to evaluate attributes concurrently while bounding per-worker RSS memory via garbage collection thresholds.

You can inspect what a release jobset evaluates locally without building everything:

```bash
# Evaluate the minimal ISO derivation path from a local nixpkgs checkout
nix-instantiate '<nixpkgs/nixos/release.nix>' \
  -A iso_minimal.x86_64-linux \
  --argstr system x86_64-linux

# Or using flakes and nix eval to inspect the drvPath of an ISO image
nix eval --raw 'nixpkgs#nixosConfigurations.minimal-iso.config.system.build.isoImage.drvPath' 2>/dev/null || \
  nix eval --raw --impure --expr '(import <nixpkgs/nixos/release.nix> {}).iso_minimal.x86_64-linux.drvPath'
```

During evaluation, `nixpkgs` enforces `hydraJobs` conventions:

- Derivations marked with `meta.broken = true` or unsupported `meta.platforms` are filtered out before entering critical jobsets.
- `constituents` of the `tested` job are curated to cover core toolchains, kernels, systemd, desktop stacks, and critical `nixosTests`.

## Stage 2: Building Packages and Running `nixosTests`

Once `.drv` files are queued, build machines pull inputs, execute builders inside isolated sandboxes (no network access, fixed `/build` directory, UID isolation), and produce immutable `/nix/store/<hash>-<name>` outputs.

Crucially, a NixOS release does not stop at compiling binaries. `nixos/tests/` contains hundreds of declarative multi-VM integration tests built on QEMU/KVM and a Python test driver (`nixos/lib/testing-python.nix`). These tests boot real NixOS kernels and systemd PID 1 inside VMs to verify:

- Bootloaders (`systemd-boot`, GRUB, UKI) and encrypted root (`LUKS2`, `systemd-cryptenroll`).
- Networking stacks (`systemd-networkd`, `NetworkManager`, firewall rules, WireGuard).
- Stateful services (PostgreSQL upgrades, Nginx TLS, container runtimes, Wayland compositors).
- Installer flows (partitioning, `nixos-install`, and booting the installed disk image).

You can run any release VM test locally on a Linux host with KVM enabled:

```bash
# Run the systemd-networkd basic test from nixpkgs
nix build 'nixpkgs#nixosTests.systemd-networkd-ipv6-ra' -L

# Or drop into an interactive Python shell to debug a failing VM test
nix run 'nixpkgs#nixosTests.openssh.driverInteractive'
```

Inside the interactive driver, `start_all()` boots the VMs, and `machine.succeed("systemctl status sshd")` executes commands over the virtio serial console.

## Stage 3: Image Composition and Closure Assembly

Release artifacts such as `iso_minimal` are themselves Nix derivations. An ISO build executes roughly four steps:

1. **System Evaluation**: Evaluates a NixOS configuration (`nixos/modules/installer/cd-dvd/installation-cd-minimal.nix`) to produce `config.system.build.toplevel`.
2. **Closure Export**: Computes the transitive runtime dependency graph (`closureInfo`) of `toplevel` and registers a pre-populated Nix store database (`/nix/store` + SQLite DB) so the live ISO can run `nixos-install` offline or inspect store paths immediately.
3. **SquashFS Creation**: Packs the entire `/nix/store` closure into a compressed `nix-store.squashfs` image using `zstd` or `xz`.
4. **ISO9660 Assembly**: Combines the kernel (`bzImage`), `initrd`, bootloader configs (`grub` / `systemd-boot` EFI image), and `nix-store.squashfs` into a hybrid bootable `.iso` via `xorriso`.

To build a minimal installation ISO directly from a pinned `nixpkgs` revision:

```bash
nix build 'github:NixOS/nixpkgs/nixos-25.11#nixosConfigurations' --no-link 2>/dev/null || \
  nix-build '<nixpkgs/nixos/release.nix>' -A iso_minimal.x86_64-linux --out-link ./result-iso
```

> [!NOTE]
> Building an ISO locally requires `squashfsTools` and `xorriso`, which Nix fetches automatically. If `cache.nixos.org` already holds the constituent packages for that exact commit, your machine downloads the binary closures and only runs the final SquashFS and `xorriso` steps locally.

## Stage 4: Binary Cache Signing and Channel Promotion

Before a release becomes visible to `nix-channel --update` or `nixpkgs` branch mirrors (such as `nixos-unstable` or `nixos-25.11`), the channel promotion pipeline performs strict ordering guarantees:

1. **NAR Compression and Upload**: Every store path referenced by the release is serialized into a Nix Archive (`.nar`), compressed (`.nar.xz` or `.nar.zst`), hashed, and uploaded to `cache.nixos.org`.
2. **Cryptographic Signing**: Each `.narinfo` metadata file is signed with the `cache.nixos.org-1` Ed25519 private key. Clients verify this signature against `trusted-public-keys` before trusting any downloaded store path.
3. **Channel Tarball Generation**: `nixos-channel-scripts` generates `nixexprs.tar.xz` (a clean snapshot of the `nixpkgs` source tree plus `programs.sqlite` for `command-not-found`), writes `git-revision`, and updates `binary-cache-url`.
4. **Atomic Pointer Flip**: Only after all store paths are verified present in the binary cache does the script update the channel's `nixos-*` git branch and release symlink.

## Reproducing and Bisecting Release Failures

When a build or test breaks in a release branch, you can reproduce the exact environment using the channel's `git-revision`:

```bash
# Inspect the exact nixpkgs commit currently backing your nixos-unstable channel
curl -fsSL https://channels.nixos.org/nixos-unstable/git-revision
echo ""

# Evaluate and build a specific package at that exact commit
REV=$(curl -fsSL https://channels.nixos.org/nixos-unstable/git-revision)
nix build "github:NixOS/nixpkgs/${REV}#hello" --rebuild
```

Passing `--rebuild` forces Nix to re-run the build locally even if the output is already in your store, allowing you to verify determinism or capture build logs.

## Failure Modes and Operational Pitfalls

| Failure Mode | Root Cause | Diagnosis & Mitigation |
| :--- | :--- | :--- |
| **`nixos-unstable` channel stalls for days** | A single blocker in `release-combined.nix` (`tested` job) is failing or timed out on Hydra. | Check `status.nixos.org` or Hydra jobset `nixos/trunk-combined` for failing `constituents`; cherry-pick or override the broken package in your flake rather than waiting blindly. |
| **404 on `cache.nixos.org` right after a commit** | You pinned a raw `nixpkgs` Git commit before Hydra finished building and uploading `.narinfo` files. | Pin the channel branch (`nixos-unstable` or `nixos-25.11`) instead of `master` or `release-25.11` HEAD, because channel branches only advance after cache upload completes. |
| **Evaluator OOM during `release.nix` checks** | Unbounded recursion or evaluating all systems simultaneously in single-process `nix-instantiate`. | Use `nix-eval-jobs --gc-roots-dir ... --max-memory-size 4096` to bound worker memory and isolate failing attributes. |
| **QEMU VM test passes locally but flakes in CI** | Timing-sensitive service startup races (e.g., `sleep 2` instead of `wait_for_unit` or `wait_for_open_port`). | Replace fixed sleeps in Python test scripts with `machine.wait_for_unit(...)` and `machine.wait_for_open_port(...)`, and test under load with `--max-jobs`. |
| **Untrusted binary cache error during local reproduction** | Custom substituter or local cache key missing from `trusted-public-keys`. | Add the public key to `nix.settings.trusted-public-keys` in `/etc/nixos/configuration.nix` or pass `--option extra-trusted-public-keys ...` as a trusted user. |
