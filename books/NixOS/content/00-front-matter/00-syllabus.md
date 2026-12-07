---
title: Syllabus
---
# Syllabus — expert path for Nix & NixOS

This curriculum progresses from deterministic build theory and Linux coexistence to multi-host NixOS fleet operations, custom packaging, evaluator internals, and production capstones. Every part pairs declarative configuration with verification gates that prove reproducibility before changes reach target hosts.

## Curriculum architecture

| Part | Focus | Core artifacts | Entry point |
| :--- | :--- | :--- | :--- |
| Front Matter | Reproducibility crisis & lab topologies | KVM/container lab, dev host, 16 GB profile | [Reproducibility Crisis](00b-reproducibility-crisis.md) |
| Concepts | Store model, Nix language, derivations, flakes | Pure `flake.nix`, `devShells`, derivations | [Why Nix Exists](../01-concepts/01-why-nix-exists.md) |
| Nix on Linux | Multi-user Nix on Fedora/Debian/Ubuntu | Standalone Home Manager, SELinux & DNF coexistence | [Nix on Linux](../02-nix-on-linux/00-index.md) |
| NixOS Host | Systemd stage-1/2, modules, storage, boot | Declarative host flake, custom modules | [NixOS Host](../03-nixos-host/00-index.md) |
| Home & Flake Layout | Multi-host flakes, `direnv`, `flake-parts` | Composable repo layout, lock discipline | [Home and Flake Layout](../04-home-and-flake-layout/00-index.md) |
| Services & Security | `sops-nix`, `agenix`, hardening, BGP, TLS | Encrypted secrets, hardened systemd units | [Services and Security](../05-services-and-security/00-index.md) |
| Packaging | `stdenv`, fetchers, overlays, cross-builds | Custom derivations, binary caches, remote builders | [Packaging](../06-packaging/00-index.md) |
| Ops & Fleet | `disko`, impermanence, `deploy-rs`, `colmena`, tests | Zero-touch provisioning, VM integration tests | [Ops and Fleet](../07-ops-and-fleet/00-index.md) |
| Internals | Evaluator, module system, daemon, Lix/Tvix | Performance profiling, CA derivations | [Internals](../08-internals/00-index.md) |
| CI/CD, Containers & IaC | GitHub Actions, multi-node VM harnesses, OCI images, Kubernetes, Terranix & OpenTofu | Nix-built containers, CI VM harnesses, multi-tenant IaC | [Binary Caches in CI](../10-cicd/01-binary-caches.md) |
| Platform & Production Labs | Monorepos, microVMs, remote builders, canarying | Production lab exercises & capstones | [Reading NixOS Infra](../14-production-labs/01-reading-nixos-infra.md) |
| Projects | Custom packages, distros, bare-metal/TPM, Rust OTA, HIL replay | End-to-end flake engineering projects | [Projects Index](../99-projects/00-index.md) |

## Baseline tooling matrix (2025–2026)

Production NixOS workflows standardize on flakes, locked inputs, and declarative deployment tools rather than mutable channels or imperative `nix-env` profiles.

```text
Evaluator / CLI   : Nix 2.24+ (or Lix 2.91+ / Determinate Nix) with nix-command & flakes
NixOS Releases    : 24.11, 25.05, 25.11 (or pinned nixos-unstable commit)
Disk & Provision  : disko + nixos-anywhere
Secrets           : sops-nix (age/YubiKey/KMS) or agenix
Fleet Deploy      : deploy-rs (magic rollback) or colmena
Dev Environments  : direnv + nix-direnv + flake devShells
Diff & Inspection : nix-diff, nvd, nix-tree, nix-output-monitor (nom)
```

> [!IMPORTANT]
> Disable or avoid imperative `nix-env -i` and mutable `nix-channel` state on managed hosts. All host and user packages belong in version-controlled `flake.nix` and `flake.lock` files.

## Verification gates and checkpoints

Each phase requires passing deterministic checks before advancing to the next layer.

### Concepts and Linux bridge

Verify that evaluation is pure, locked, and reproducible across machines:

```bash
# Confirm flakes and nix-command are active
nix --version
nix show-config | grep -E 'experimental-features|substituters'

# Evaluate and check a flake without building outputs
nix flake check --no-build

# Inspect the exact runtime closure of a package
nix path-info -rsSh nixpkgs#ripgrep
```

### NixOS host and module composition

Verify host configurations inside ephemeral QEMU VMs before touching physical disks:

```bash
# Build a QEMU test VM from the host flake attribute
nixos-rebuild build-vm --flake .#lab-dev

# Compare two system closures before switching
nix store diff-closures /run/current-system ./result
```

### Fleet, packaging, and production operations

Verify multi-node deployments with automated VM tests and magic-rollback safeguards:

```bash
# Run declarative NixOS integration tests in QEMU
nix build .#checks.x86_64-linux.service-integration

# Dry-run or deploy with automatic rollback on SSH loss
deploy --dry-activate .#edge-node
```

## Progression failure modes

| Failure mode | Root cause | Prevention |
| :--- | :--- | :--- |
| Unreproducible CI builds | Unpinned `nixpkgs` channel or `--impure` flag | Pin all inputs in `flake.lock`; fail CI on dirty git trees |
| Infinite recursion in modules | Evaluating `config` inside `imports` or conditional `mkIf` keys | Keep `imports` static; use `lib.mkIf` only inside `config` values |
| Secrets leaked into `/nix/store` | Encrypting omitted or plaintext key committed to git | Flakes copy all git-tracked files to world-readable `/nix/store`; encrypt with `sops` or `age` before `git add` |
| `/boot` or `/` exhaustion | Unbounded NixOS generations and uncollected store paths | Configure `boot.loader.systemd-boot.configurationLimit` and `nix.gc.automatic` |

## Lab paths

Select the lab profile that matches available hardware before starting [Why Nix Exists](../01-concepts/01-why-nix-exists.md):

- [Lab 0 — Overview and Roles](01a-lab-overview-and-roles.md): Role separation across operator workstation, builder/cache, and target nodes.
- [Lab 0A — Single-Server KVM and Containers](01b-lab-journey-single-server.md): Running the full topology on one Linux host with libvirt and `systemd-nspawn`.
- [Lab 0B — NixOS Development Machine](01c-lab-nixos-dev-machine.md): Dedicated workstation configuration for fast flake evaluation and VM testing.
- [Lab 0C — HP EliteBook 2570p Profile](01d-lab-elitebook-2570p.md): Tuning NixOS for 16 GB RAM, 4-thread CPUs, and early-UEFI hardware.
